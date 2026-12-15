"""검색 심의 흐름을 LangGraph 그래프로 나눈 뼈대 (1단계: 기존 동작 그대로).

retrieval_evidence.evaluate_with_search()가 한 함수 안에서 차례대로 하던 일을 노드로 나눴다.
각 노드는 기존 함수를 그대로 부르므로 결과(완료 통지 본문)는 evaluate_with_search()와 같아야 한다.

    START → search ─┬→ supplement ─┬→ to_evidence ─┬→ judge → END
                    │  (옵션일 때)   │               │
                    └───────────────┴───────────────┴→ END (실패 결과가 이미 정해졌을 때)

- search: 첨부 확인 → §11 검색 요청 → 검색기 호출 (retrieval_request, search)
- supplement: 보완 검색 실험 옵션(R3bSupplement 등)을 줬을 때만 지나간다. 근거 부족 판단은 그 객체 안에서 한다
- to_evidence: 검색기 응답 → 판정 입력(FixedSearchResult) 변환 (search_from_retrieval)
- judge: 판정 모델 호출과 응답 검증 (fixed_review.evaluate_search). 검증 노드 분리는 자기성찰을 붙일 때 한다

시간 제한(deadline)을 주면 노드에 들어가기 전마다 확인하고, 지났으면 완료 통지 없이 멈춘다(timed_out).
그때까지 한 일(검색 응답 등)은 체크포인터에 남아 재시도가 이어 쓸 수 있다 (reusable_payload).
재시도면 이전 실행의 검색 응답(payload)을 넣어 시작한다. 그러면 search·supplement를 건너뛰고 to_evidence부터 돈다.
검색하는 동안 보낸 진행 기록(search_events)도 함께 저장해 두고, 재시도 때 다시 보낸다.
화면의 지식 그래프 경로는 이 기록으로 그리므로, 검색을 건너뛰어도 첫 실행과 같은 경로가 보인다.

State에는 체크포인터에 저장할 수 있는 값(JSON으로 바꿀 수 있는 dict·문자열)만 둔다.
작업(job)·검색기·판정 모델·진행 기록 통로는 그래프를 만들 때 넘긴다.
운영 워커(review_worker.run_one)는 아직 이 모듈을 쓰지 않는다. 전환은 결과가 같은지 확인한 뒤 따로 한다.
"""

import logging
import time
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from .fixed_review import FixedSearchResult, Judge, _attachments_unsupported, _fail, evaluate_search
from .retrieval_evidence import (KST, Search, _emit_judged, _progress_judge, retrieval_request,
                                 search_from_retrieval)
from .review_jobs import ReviewJob
from src.retrieval.progress import now_iso
from src.retrieval.search_snapshot import response_json

logger = logging.getLogger(__name__)

Supplement = Callable[[ReviewJob, dict, dict], dict]
NODES = ("search", "supplement", "to_evidence", "judge")


class ReviewState(TypedDict, total=False):
    as_of: str                 # 심의 기준일 (YYYY-MM-DD)
    request: dict[str, Any]    # §11 검색 요청
    payload: dict[str, Any]    # 검색기 응답 (보완 검색을 했으면 병합한 응답)
    evidence: dict[str, Any]   # 판정 입력 FixedSearchResult (camelCase JSON)
    completion: dict[str, Any]  # 완료 통지 본문. 정해지면 남은 노드를 건너뛰고 끝낸다
    timed_out: bool            # 시간 제한이 지나 멈췄다 (완료 통지 없음)
    reused_from: str           # 검색 응답을 이어 쓴 이전 실행의 runId
    search_events: list[dict[str, Any]]  # 검색하는 동안 보낸 진행 기록 (재시도 때 다시 보낸다)


def _search_failed(job: ReviewJob, exc: Exception) -> dict:
    """evaluate_with_search()와 같은 실패 분류: 형식 오류든 호출 예외든 SEARCH_FAILED."""
    if isinstance(exc, ValidationError):
        return _fail(job, "SEARCH_FAILED", f"검색기 응답이 §11 형식과 다름 (오류 {exc.error_count()}개)")
    return _fail(job, "SEARCH_FAILED", f"검색기 호출 실패: {type(exc).__name__}: {exc}")


def build_review_graph(job: ReviewJob, search: Search, judge: Judge, *, supplement: Supplement | None = None,
                       on_progress=None, checkpointer=None, deadline: float | None = None):
    """작업 한 건의 검색 심의 그래프를 만든다. checkpointer를 주면 노드마다 State를 저장한다.

    deadline은 time.monotonic() 기준 시각이다. 지나면 다음 노드를 시작하지 않고 timed_out으로 끝낸다.
    """

    def search_node(state: ReviewState) -> ReviewState:
        if failed := _attachments_unsupported(job):
            return {"completion": failed}
        request = retrieval_request(job, date.fromisoformat(state["as_of"]))
        events: list[dict] = []

        def record(event: dict) -> None:
            events.append(event)
            on_progress(event)

        try:
            response = search(request, on_progress=record) if on_progress is not None else search(request)
            payload = response_json(response)
        except Exception as exc:  # noqa: BLE001 - 어댑터 밖 예외도 심의 실패로 알린다
            return {"request": request, "completion": _search_failed(job, exc)}
        return {"request": request, "payload": payload, "search_events": events}

    def supplement_node(state: ReviewState) -> ReviewState:
        try:
            return {"payload": supplement(job, state["request"], state["payload"])}
        except Exception as exc:  # noqa: BLE001
            return {"completion": _search_failed(job, exc)}

    def to_evidence_node(state: ReviewState) -> ReviewState:
        payload = state["payload"]
        try:
            evidence = search_from_retrieval(payload, job)
        except Exception as exc:  # noqa: BLE001
            return {"completion": _search_failed(job, exc)}
        if payload.get("failure"):
            logger.warning("검색기 실패 사유 runId=%s indexVersion=%s failure=%s",
                           job.run_id, payload.get("indexVersion"), payload["failure"])
        return {"evidence": evidence.model_dump(mode="json", by_alias=True)}

    def judge_node(state: ReviewState) -> ReviewState:
        evidence = FixedSearchResult.model_validate(state["evidence"])
        return {"completion": evaluate_search(job, evidence, judge)}

    def in_time(node):
        def run(state: ReviewState) -> ReviewState:
            if deadline is not None and time.monotonic() >= deadline:
                logger.warning("시간 제한이 지나 심의를 멈춥니다 runId=%s 다음 단계=%s", job.run_id, node.__name__)
                return {"timed_out": True}
            return node(state)
        return run

    def after(next_node: str):
        def route(state: ReviewState) -> str:
            return END if "completion" in state or state.get("timed_out") else next_node
        return route

    def start(state: ReviewState) -> str:
        return "to_evidence" if "payload" in state else "search"  # 재시도: 이전 검색 응답을 이어 쓴다

    graph = StateGraph(ReviewState)
    graph.add_node("search", in_time(search_node))
    graph.add_node("to_evidence", in_time(to_evidence_node))
    graph.add_node("judge", in_time(judge_node))
    graph.add_conditional_edges(START, start, ["search", "to_evidence"])
    if supplement is not None:
        graph.add_node("supplement", in_time(supplement_node))
        graph.add_conditional_edges("search", after("supplement"), ["supplement", END])
        graph.add_conditional_edges("supplement", after("to_evidence"), ["to_evidence", END])
    else:
        graph.add_conditional_edges("search", after("to_evidence"), ["to_evidence", END])
    graph.add_conditional_edges("to_evidence", after("judge"), ["judge", END])
    graph.add_edge("judge", END)
    return graph.compile(checkpointer=checkpointer)


def thread_config(job: ReviewJob) -> dict:
    """체크포인터의 대화방 번호(thread_id)는 실행 번호(runId)다."""
    return {"configurable": {"thread_id": job.run_id}}


def reusable_search(checkpointer, previous_run_id: str, as_of: date) -> tuple[dict, list[dict]] | None:
    """이전 실행에서 이어 쓸 (검색 응답, 검색 진행 기록). 같은 심의 기준일이고 검색이 성공했을 때만 준다.

    날짜가 바뀌면 시행 중인 조항이 달라질 수 있어 처음부터 다시 찾는다.
    진행 기록이 없는 예전 체크포인트면 빈 목록이다 (검색 결과는 그대로 이어 쓴다).
    """
    saved = checkpointer.get_tuple({"configurable": {"thread_id": previous_run_id}})
    if saved is None:
        return None
    values = saved.checkpoint.get("channel_values", {})
    payload = values.get("payload")
    if not payload or values.get("as_of") != as_of.isoformat() or payload.get("status") == "FAILED":
        return None
    if (values.get("completion") or {}).get("error", {}).get("code") == "SEARCH_FAILED":
        return None
    return payload, list(values.get("search_events") or [])


def reusable_payload(checkpointer, previous_run_id: str, as_of: date) -> dict | None:
    """이어 쓸 검색 응답만 (reusable_search 참고)."""
    found = reusable_search(checkpointer, previous_run_id, as_of)
    return found[0] if found is not None else None


def _replay(on_progress, events: list[dict]) -> None:
    """이전 실행의 검색 진행 기록을 지금 시각으로 다시 보낸다. 순번(seq)은 이번 실행의 통로가 새로 붙인다."""
    for event in events:
        on_progress({key: value for key, value in event.items() if key != "seq"} | {"occurredAt": now_iso()})


def evaluate_with_graph(job: ReviewJob, search: Search, judge: Judge, as_of: date | None = None,
                        supplement: Supplement | None = None, on_progress=None, checkpointer=None,
                        deadline: float | None = None, previous_run_id: str | None = None) -> dict | None:
    """evaluate_with_search()와 같은 입력·출력. 흐름만 그래프로 돈다.

    on_progress를 주면 검색기에 넘기고 판정 기록(JUDGING·JUDGED)도 기존과 같은 순서로 남긴다.
    deadline이 지나 멈추면 None을 돌려준다 (완료 통지를 보내지 않는다. 백엔드가 시간 초과로 실패 처리한다).
    previous_run_id(재시도 전 실행)와 checkpointer를 주면 그 실행의 검색 응답을 이어 쓸 수 있을 때 검색을 건너뛴다.
    """
    seen: dict = {}
    wrapped = judge if on_progress is None else _progress_judge(judge, on_progress, seen)
    graph = build_review_graph(job, search, wrapped, supplement=supplement, on_progress=on_progress,
                               checkpointer=checkpointer, deadline=deadline)
    config = thread_config(job) if checkpointer is not None else None
    day = as_of or datetime.now(KST).date()
    start: ReviewState = {"as_of": day.isoformat()}
    if checkpointer is not None and previous_run_id and not _attachments_unsupported(job):
        if (found := reusable_search(checkpointer, previous_run_id, day)) is not None:
            payload, events = found
            logger.info("재시도 전 실행의 검색 결과를 이어 씁니다 runId=%s 이전 runId=%s 진행 기록=%d건",
                        job.run_id, previous_run_id, len(events))
            start |= {"payload": payload, "reused_from": previous_run_id, "search_events": events}
            if on_progress is not None:
                _replay(on_progress, events)  # 화면이 첫 실행과 같은 경로를 그리도록
    state = graph.invoke(start, config)
    if state.get("timed_out"):
        return None
    completion = state["completion"]
    if on_progress is not None:
        _emit_judged(on_progress, completion, seen.get("prediction"), seen.get("started", False))
    return completion
