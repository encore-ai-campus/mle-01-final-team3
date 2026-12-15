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

State에는 체크포인터에 저장할 수 있는 값(JSON으로 바꿀 수 있는 dict·문자열)만 둔다.
작업(job)·검색기·판정 모델·진행 기록 통로는 그래프를 만들 때 넘긴다.
운영 워커(review_worker.run_one)는 아직 이 모듈을 쓰지 않는다. 전환은 결과가 같은지 확인한 뒤 따로 한다.
"""

import logging
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from .fixed_review import FixedSearchResult, Judge, _attachments_unsupported, _fail, evaluate_search
from .retrieval_evidence import (KST, Search, _emit_judged, _progress_judge, retrieval_request,
                                 search_from_retrieval)
from .review_jobs import ReviewJob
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


def _search_failed(job: ReviewJob, exc: Exception) -> dict:
    """evaluate_with_search()와 같은 실패 분류: 형식 오류든 호출 예외든 SEARCH_FAILED."""
    if isinstance(exc, ValidationError):
        return _fail(job, "SEARCH_FAILED", f"검색기 응답이 §11 형식과 다름 (오류 {exc.error_count()}개)")
    return _fail(job, "SEARCH_FAILED", f"검색기 호출 실패: {type(exc).__name__}: {exc}")


def build_review_graph(job: ReviewJob, search: Search, judge: Judge, *, supplement: Supplement | None = None,
                       on_progress=None, checkpointer=None):
    """작업 한 건의 검색 심의 그래프를 만든다. checkpointer를 주면 노드마다 State를 저장한다."""

    def search_node(state: ReviewState) -> ReviewState:
        if failed := _attachments_unsupported(job):
            return {"completion": failed}
        request = retrieval_request(job, date.fromisoformat(state["as_of"]))
        try:
            response = search(request, on_progress=on_progress) if on_progress is not None else search(request)
            payload = response_json(response)
        except Exception as exc:  # noqa: BLE001 - 어댑터 밖 예외도 심의 실패로 알린다
            return {"request": request, "completion": _search_failed(job, exc)}
        return {"request": request, "payload": payload}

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

    def after(next_node: str):
        def route(state: ReviewState) -> str:
            return END if "completion" in state else next_node
        return route

    graph = StateGraph(ReviewState)
    graph.add_node("search", search_node)
    graph.add_node("to_evidence", to_evidence_node)
    graph.add_node("judge", judge_node)
    graph.add_edge(START, "search")
    if supplement is not None:
        graph.add_node("supplement", supplement_node)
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


def evaluate_with_graph(job: ReviewJob, search: Search, judge: Judge, as_of: date | None = None,
                        supplement: Supplement | None = None, on_progress=None, checkpointer=None) -> dict:
    """evaluate_with_search()와 같은 입력·출력. 흐름만 그래프로 돈다.

    on_progress를 주면 검색기에 넘기고 판정 기록(JUDGING·JUDGED)도 기존과 같은 순서로 남긴다.
    """
    seen: dict = {}
    wrapped = judge if on_progress is None else _progress_judge(judge, on_progress, seen)
    graph = build_review_graph(job, search, wrapped, supplement=supplement, on_progress=on_progress,
                               checkpointer=checkpointer)
    config = thread_config(job) if checkpointer is not None else None
    state = graph.invoke({"as_of": (as_of or datetime.now(KST).date()).isoformat()}, config)
    completion = state["completion"]
    if on_progress is not None:
        _emit_judged(on_progress, completion, seen.get("prediction"), seen.get("started", False))
    return completion
