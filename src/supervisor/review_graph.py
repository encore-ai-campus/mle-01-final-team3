"""검색 심의 흐름을 LangGraph 그래프로 나눈 뼈대 (1단계: 기존 동작 그대로).

retrieval_evidence.evaluate_with_search()가 한 함수 안에서 차례대로 하던 일을 노드로 나눴다.
각 노드는 기존 함수를 그대로 부르므로 결과(완료 통지 본문)는 evaluate_with_search()와 같아야 한다.

    START → (plan) → search ─┬→ supplement ─┬→ (rescue/retry) ─┬→ to_evidence ─┬→ judge → check → END
                             │  (옵션일 때)   │  (근거 부족)      │               │
                             └───────────────┴──────────────────┴───────────────┴→ END (실패 결과가 이미 정해졌을 때)

- search: 첨부 확인 → §11 검색 요청 → 검색기 호출 (retrieval_request, search)
- supplement: 보완 검색 실험 옵션(R3bSupplement 등)을 줬을 때만 지나간다. 근거 부족 판단은 그 객체 안에서 한다
- to_evidence: 검색기 응답 → 판정 입력(FixedSearchResult) 변환 (search_from_retrieval)
- judge: 판정 모델 호출과 응답 검증 (fixed_review.evaluate_search). 검증 노드 분리는 자기성찰을 붙일 때 한다
- plan(계획, "검토 방식 정하기"): planner를 줬을 때만. 고정 규칙으로 검색 전략·추가 근거 확인 여부를 정한다 (review_plan)
- rescue(안전장치): 계획이 있고, LLM 없는 전략으로 찾았는데 법령 근거가 0건이면 LLM 전략으로 한 번 더 찾는다
- retry(재검색 루프, 옵션): rescue 대신. 회차마다 결과를 보고 방법을 고른다 (review_retry retry-v2, 기본 꺼짐).
  찾은 법령 조항 중 아직 따라가지 않은 조항이 있으면 3홉 인용 조항 확장(hop, 비OpenAI), 새로 붙은 조항은 다음 회차 출발점.
  법령 근거가 부족하고 따라갈 조항도 없으면 LLM 보조 전략(OpenAI 1회). 새 조항이 없거나 상한이면 멈춘다
- check(판정 일관성 점검, 자기성찰 대안): 규칙으로 판정과 근거가 맞는지 보고 "법무 검토 필요" 표시(review_flags)만 남긴다.
  표시가 있으면 완료 통지의 report.legalCheckFlags에도 싣는다. 판정은 바꾸지 않고, 시간 제한에도 걸리지 않는다 (review_checks)

시간 제한(deadline)을 주면 노드에 들어가기 전마다 확인하고, 지났으면 완료 통지 없이 멈춘다(timed_out).
그때까지 한 일(검색 응답 등)은 체크포인터에 남아 재시도가 이어 쓸 수 있다 (reusable_payload).
재시도면 이전 실행의 검색 응답(payload)을 넣어 시작한다. 그러면 search·supplement를 건너뛰고 to_evidence부터 돈다.
검색하는 동안 보낸 진행 기록(search_events)도 함께 저장해 두고, 재시도 때 다시 보낸다.
화면의 지식 그래프 경로는 이 기록으로 그리므로, 검색을 건너뛰어도 첫 실행과 같은 경로가 보인다.

State에는 체크포인터에 저장할 수 있는 값(JSON으로 바꿀 수 있는 dict·문자열)만 둔다.
작업(job)·검색기·판정 모델·진행 기록 통로는 그래프를 만들 때 넘긴다.
운영 워커(review_worker.run_one)는 AGENT_REVIEW_GRAPH=on일 때 이 모듈을 쓴다. 계획 단계는 AGENT_REVIEW_PLAN=on일 때만.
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
                                 review_search_payload, search_from_retrieval)
from .review_jobs import ReviewJob
from .review_checks import CHECKS_VERSION, check_report
from .review_plan import LLM_STRATEGY, legal_result_count, needs_rescue, search_openai_calls
from .review_retry import HOP_METHOD, RetryPolicy, evidence_gaps, hop_frontier, legal_chunk_ids, next_method
from src.retrieval.progress import now_iso

logger = logging.getLogger(__name__)

Supplement = Callable[[ReviewJob, dict, dict], dict]
HopAugment = Callable[[ReviewJob, dict, dict, list], dict]  # 3홉 확장 보강 함수 (review_retry.make_hop_augmenter)
NODES = ("plan", "search", "supplement", "rescue", "retry", "to_evidence", "judge", "check")
SearchWith = Callable[[str], Search]  # 검색 전략 이름 → 그 전략으로 찾는 검색기


class ReviewState(TypedDict, total=False):
    as_of: str                 # 심의 기준일 (YYYY-MM-DD)
    request: dict[str, Any]    # §11 검색 요청
    payload: dict[str, Any]    # 검색기 응답 (보완 검색을 했으면 병합한 응답)
    evidence: dict[str, Any]   # 판정 입력 FixedSearchResult (camelCase JSON)
    completion: dict[str, Any]  # 완료 통지 본문. 정해지면 남은 노드를 건너뛰고 끝낸다
    timed_out: bool            # 시간 제한이 지나 멈췄다 (완료 통지 없음)
    reused_from: str           # 검색 응답을 이어 쓴 이전 실행의 runId
    search_events: list[dict[str, Any]]  # 검색하는 동안 보낸 진행 기록 (재시도 때 다시 보낸다)
    plan: dict[str, Any]       # 계획 (review_plan). 계획 단계를 켰을 때만
    openai_calls: int          # 검색에서 쓸 수 있었던 OpenAI 호출 수의 합 (상한 확인용)
    retry_methods: list[str]   # 재검색 루프에서 회차마다 쓴 방법 (hop 또는 전략 이름). 루프를 켰을 때만
    hop_expanded: list[str]    # 3홉 출발점으로 이미 쓴 법령 chunkId (같은 조항에서 다시 출발하지 않는다)
    retry_log: list[dict[str, Any]]  # 회차 기록: round·method·origins·added·legal (측정·로그용)
    review_flags: list[dict[str, Any]]  # 판정 일관성 점검의 "법무 검토 필요" 표시 (있으면 보고서의 legalCheckFlags에도 싣는다)


def _search_failed(job: ReviewJob, exc: Exception) -> dict:
    """evaluate_with_search()와 같은 실패 분류: 형식 오류든 호출 예외든 SEARCH_FAILED."""
    if isinstance(exc, ValidationError):
        return _fail(job, "SEARCH_FAILED", f"검색기 응답이 §11 형식과 다름 (오류 {exc.error_count()}개)")
    return _fail(job, "SEARCH_FAILED", f"검색기 호출 실패: {type(exc).__name__}")


def build_review_graph(job: ReviewJob, search: Search, judge: Judge, *, supplement: Supplement | None = None,
                       on_progress=None, checkpointer=None, deadline: float | None = None,
                       planner: Callable[[ReviewJob], dict] | None = None, search_with: SearchWith | None = None,
                       retry: RetryPolicy | None = None, hop: HopAugment | None = None):
    """작업 한 건의 검색 심의 그래프를 만든다. checkpointer를 주면 노드마다 State를 저장한다.

    deadline은 time.monotonic() 기준 시각이다. 지나면 다음 노드를 시작하지 않고 timed_out으로 끝낸다.
    planner(job → 계획)를 주면 맨 앞에 계획 단계를 둔다. search_with(전략 → 검색기)를 주면 계획이 고른 전략으로 찾는다.
    planner가 없으면 그래프와 결과는 계획 단계를 넣기 전과 같다.
    retry(RetryPolicy)를 주면 판정 전 재검색 루프를 안전장치(rescue) 대신 둔다 (review_retry, 기본 꺼짐).
    루프는 planner·search_with가 있어야 전략을 바꿔 다시 찾을 수 있다. retry가 없으면 그래프는 예전과 같다.
    """

    def searcher(strategy: str | None) -> Search:
        return search_with(strategy) if search_with is not None and strategy else search

    def run_search(use: Search, request: dict) -> tuple[dict, list[dict]]:
        events: list[dict] = []

        def record(event: dict) -> None:
            events.append(event)
            on_progress(event)

        response = use(request, on_progress=record) if on_progress is not None else use(request)
        return review_search_payload(response, request), events

    def plan_node(state: ReviewState) -> ReviewState:
        plan = planner(job)
        logger.info("계획 runId=%s 규칙=%s 검색 전략=%s 추가 근거 확인=%s 기본 계획 대체=%s 이유=%s", job.run_id,
                    plan.get("version"), plan.get("strategy"), plan.get("supplement"), plan.get("fallback"),
                    " / ".join(plan.get("reasons") or []))
        return {"plan": plan}

    def search_node(state: ReviewState) -> ReviewState:
        if failed := _attachments_unsupported(job):
            return {"completion": failed}
        request = retrieval_request(job, date.fromisoformat(state["as_of"]))
        strategy = (state.get("plan") or {}).get("strategy")
        try:
            payload, events = run_search(searcher(strategy), request)
        except Exception as exc:  # noqa: BLE001 - 어댑터 밖 예외도 심의 실패로 알린다
            return {"request": request, "completion": _search_failed(job, exc)}
        return {"request": request, "payload": payload, "search_events": events,
                "openai_calls": search_openai_calls(strategy or "")}

    def rescue_node(state: ReviewState) -> ReviewState:
        logger.warning("법령 근거가 0건이라 %s 전략으로 한 번 더 찾습니다 runId=%s", LLM_STRATEGY, job.run_id)
        try:
            payload, events = run_search(searcher(LLM_STRATEGY), state["request"])
        except Exception as exc:  # noqa: BLE001 - 다시 찾기 실패는 처음 결과로 계속한다
            logger.warning("다시 찾기 실패 runId=%s 처음 결과로 계속합니다: %s", job.run_id, type(exc).__name__)
            return {"openai_calls": state.get("openai_calls", 0) + 1}
        return {"payload": payload, "search_events": [*state.get("search_events", []), *events],
                "openai_calls": state.get("openai_calls", 0) + 1}

    def retry_node(state: ReviewState) -> ReviewState:
        tried, expanded = state.get("retry_methods", []), state.get("hop_expanded", [])
        payload = state["payload"]
        method = next_method(state.get("plan"), tried, state.get("openai_calls", 0), payload=payload,
                             policy=retry, hop_available=hop is not None, expanded=expanded)
        if method is None:  # 더 쓸 방법·예산이 없다. 지금까지 찾은 결과로 판정한다
            return {}
        round_no, log = len(tried) + 1, state.get("retry_log", [])
        if method == HOP_METHOD:  # 3홉 확장: 출발 조항의 인용 조항을 덧붙인다 (비OpenAI, 검색 다시 돌지 않음)
            origins = hop_frontier(payload, expanded)
            try:
                request = state["request"]
                merged = review_search_payload(hop(job, request, payload, origins), request)
            except Exception as exc:  # noqa: BLE001 - 홉 확장 실패는 지금까지의 결과로 계속한다
                logger.warning("3홉 확장 실패 runId=%s 지금까지의 결과로 계속합니다: %s",
                               job.run_id, type(exc).__name__)
                merged = payload
            before = set(legal_chunk_ids(payload))
            added = [cid for cid in legal_chunk_ids(merged) if cid not in before]
            logger.info("재검색 루프 %d/%d회차 runId=%s 3홉 확장: 출발 조항 %d개 → 새 인용 조항 %d개%s",
                        round_no, retry.limit, job.run_id, len(origins), len(added),
                        "" if added else " (더 따라갈 조항 없음)")
            entry = {"round": round_no, "method": HOP_METHOD, "origins": len(origins), "added": added,
                     "legal": legal_result_count(merged)}
            return {"payload": merged, "retry_methods": [*tried, HOP_METHOD],
                    "hop_expanded": [*expanded, *origins], "retry_log": [*log, entry]}
        # LLM 보조 전략: 법령 근거가 부족해 검색을 다시 돌린다 (OpenAI 1회)
        gaps = evidence_gaps(payload, retry)
        logger.warning("재검색 루프 %d/%d회차 runId=%s 근거 부족(%s)으로 %s 전략으로 다시 찾습니다",
                       round_no, retry.limit, job.run_id, " / ".join(gaps), method)
        openai_calls = state.get("openai_calls", 0) + search_openai_calls(method)
        entry = {"round": round_no, "method": method, "gaps": gaps}
        try:
            new_payload, events = run_search(searcher(method), state["request"])
        except Exception as exc:  # noqa: BLE001 - 다시 찾기 실패는 지금까지의 결과로 계속한다
            logger.warning("다시 찾기 실패 runId=%s 지금까지의 결과로 계속합니다: %s",
                           job.run_id, type(exc).__name__)
            return {"retry_methods": [*tried, method], "openai_calls": openai_calls,
                    "retry_log": [*log, {**entry, "failed": True, "legal": legal_result_count(payload)}]}
        return {"payload": new_payload, "search_events": [*state.get("search_events", []), *events],
                "retry_methods": [*tried, method], "openai_calls": openai_calls,
                "retry_log": [*log, {**entry, "legal": legal_result_count(new_payload)}]}

    def supplement_node(state: ReviewState) -> ReviewState:
        try:
            request = state["request"]
            payload = supplement(job, request, state["payload"])
            return {"payload": review_search_payload(payload, request)}
        except Exception as exc:  # noqa: BLE001
            return {"completion": _search_failed(job, exc)}

    def to_evidence_node(state: ReviewState) -> ReviewState:
        try:
            request = state.get("request") or retrieval_request(job, date.fromisoformat(state["as_of"]))
            payload = review_search_payload(state["payload"], request)
            evidence = search_from_retrieval(payload, job)
        except Exception as exc:  # noqa: BLE001
            return {"completion": _search_failed(job, exc)}
        if payload.get("failure"):
            logger.warning("검색기가 실패 상태를 반환했습니다 runId=%s", job.run_id)
        return {"evidence": evidence.model_dump(mode="json", by_alias=True)}

    def judge_node(state: ReviewState) -> ReviewState:
        evidence = FixedSearchResult.model_validate(state["evidence"])
        return {"completion": evaluate_search(job, evidence, judge)}

    def check_node(state: ReviewState) -> ReviewState:
        if "completion" not in state:  # 판정 직전에 시간 제한으로 멈췄다
            return {}
        completion = state["completion"]
        existing_flags = (completion.get("report") or {}).get("legalCheckFlags", [])
        try:
            flags = [*existing_flags, *check_report(completion, state["evidence"], job.text, state["as_of"])]
        except Exception as exc:  # noqa: BLE001 - 점검 오류는 심의 결과에 영향을 주지 않는다
            logger.warning("판정 일관성 점검을 건너뜁니다 runId=%s error=%s", job.run_id, type(exc).__name__)
            return {"review_flags": existing_flags}
        if flags:
            logger.warning("법무 검토 필요 runId=%s 점검=%s 표시=%s", job.run_id, CHECKS_VERSION,
                           " / ".join(f"{f['rule']}: {f['message']}" for f in flags))
            # 판정은 그대로 두고 표시만 보고서에 싣는다 (백엔드 reports.legal_check_flags)
            report = {**completion["report"], "legalCheckFlags": flags}
            return {"review_flags": flags, "completion": {**completion, "report": report}}
        return {"review_flags": flags}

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

    def stopped(state: ReviewState) -> bool:
        return "completion" in state or bool(state.get("timed_out"))

    def after_search(state: ReviewState) -> str:
        if stopped(state):
            return END
        if supplement is not None and (state.get("plan") or {}).get("supplement", True):
            return "supplement"  # 계획이 없으면 예전처럼 옵션을 준 대로 돈다
        return after_supplement(state)

    def wants_retry(state: ReviewState) -> bool:
        """재검색 루프가 있고, 반복 상한이 남았고, 이번 결과로 쓸 방법(홉 출발 조항 또는 근거 부족 시 LLM)이 있을 때만."""
        if retry is None or stopped(state):
            return False
        tried = state.get("retry_methods", [])
        if len(tried) >= retry.limit:
            return False
        return next_method(state.get("plan"), tried, state.get("openai_calls", 0), payload=state["payload"],
                           policy=retry, hop_available=hop is not None,
                           expanded=state.get("hop_expanded", [])) is not None

    def after_supplement(state: ReviewState) -> str:
        if stopped(state):
            return END
        if retry is not None:  # 루프를 켜면 안전장치(rescue) 대신 루프가 돈다
            return "retry" if wants_retry(state) else "to_evidence"
        if planner is not None and needs_rescue(state.get("plan"), state["payload"], state.get("openai_calls", 0)):
            return "rescue"
        return "to_evidence"

    def after_retry(state: ReviewState) -> str:
        if stopped(state):
            return END
        return "retry" if wants_retry(state) else "to_evidence"

    def start(state: ReviewState) -> str:
        if "payload" in state:
            return "to_evidence"  # 재시도: 이전 검색 응답을 이어 쓴다 (계획·검색을 건너뛴다)
        return "plan" if planner is not None else "search"

    graph = StateGraph(ReviewState)
    graph.add_node("search", in_time(search_node))
    graph.add_node("to_evidence", in_time(to_evidence_node))
    graph.add_node("judge", in_time(judge_node))
    first = ["search", "to_evidence"]
    if planner is not None:
        graph.add_node("plan", in_time(plan_node))
        graph.add_conditional_edges("plan", after("search"), ["search", END])
        first.append("plan")
    if retry is not None:  # 루프를 켜면 안전장치(rescue) 대신 재검색 루프를 둔다
        graph.add_node("retry", in_time(retry_node))
        graph.add_conditional_edges("retry", after_retry, ["retry", "to_evidence", END])
    elif planner is not None:
        graph.add_node("rescue", in_time(rescue_node))
        graph.add_conditional_edges("rescue", after("to_evidence"), ["to_evidence", END])
    graph.add_conditional_edges(START, start, first)
    escalate = ["retry"] if retry is not None else (["rescue"] if planner is not None else [])
    nexts = ["to_evidence", END] + escalate
    if supplement is not None:
        graph.add_node("supplement", in_time(supplement_node))
        graph.add_conditional_edges("search", after_search, ["supplement", *nexts])
        graph.add_conditional_edges("supplement", after_supplement, nexts)
    else:
        graph.add_conditional_edges("search", after_search, nexts)
    graph.add_conditional_edges("to_evidence", after("judge"), ["judge", END])
    graph.add_node("check", check_node)  # 시간 제한 확인 없이 돈다 (모델 호출 없음, 판정 결과를 버리지 않게)
    graph.add_edge("judge", "check")
    graph.add_edge("check", END)
    return graph.compile(checkpointer=checkpointer)


def thread_config(job: ReviewJob) -> dict:
    """체크포인터의 대화방 번호(thread_id)는 실행 번호(runId)다."""
    return {"configurable": {"thread_id": job.run_id}}


def reusable_search(checkpointer, previous_run_id: str, as_of: date,
                    active_index_version: str | None = None, request: dict | None = None) -> tuple[dict, list[dict]] | None:
    """같은 기준일과 활성 색인에서 성공한 이전 검색 응답 및 진행 기록만 돌려준다.

    날짜가 바뀌면 시행 중인 조항이 달라질 수 있어 처음부터 다시 찾는다.
    진행 기록이 없는 예전 체크포인트면 빈 목록이다 (검색 결과는 그대로 이어 쓴다).
    """
    if not active_index_version:
        return None
    saved = checkpointer.get_tuple({"configurable": {"thread_id": previous_run_id}})
    if saved is None:
        return None
    values = saved.checkpoint.get("channel_values", {})
    payload = values.get("payload")
    if not payload or values.get("as_of") != as_of.isoformat() or payload.get("status") == "FAILED":
        return None
    if payload.get("indexVersion") != active_index_version:
        return None
    if request is not None:
        previous = values.get("request") or {}
        if any(previous.get(field) != value for field, value in request.items()
               if field not in {"runId", "requestId"}):
            return None
        try:
            if review_search_payload(payload, request) != payload:
                return None
        except (AttributeError, TypeError, ValueError):
            return None
    if (values.get("completion") or {}).get("error", {}).get("code") == "SEARCH_FAILED":
        return None
    return payload, list(values.get("search_events") or [])


def reusable_payload(checkpointer, previous_run_id: str, as_of: date,
                     active_index_version: str | None = None) -> dict | None:
    """이어 쓸 검색 응답만 (reusable_search 참고)."""
    found = reusable_search(checkpointer, previous_run_id, as_of, active_index_version)
    return found[0] if found is not None else None


def _replay(on_progress, events: list[dict]) -> None:
    """이전 실행의 검색 진행 기록을 지금 시각으로 다시 보낸다. 순번(seq)은 이번 실행의 통로가 새로 붙인다."""
    for event in events:
        on_progress({key: value for key, value in event.items() if key != "seq"} | {"occurredAt": now_iso()})


def evaluate_with_graph(job: ReviewJob, search: Search, judge: Judge, as_of: date | None = None,
                        supplement: Supplement | None = None, on_progress=None, checkpointer=None,
                        deadline: float | None = None, previous_run_id: str | None = None,
                        planner: Callable[[ReviewJob], dict] | None = None,
                        search_with: SearchWith | None = None,
                        retry: RetryPolicy | None = None, hop: HopAugment | None = None,
                        trace: dict | None = None, active_index_version: str | None = None) -> dict | None:
    """evaluate_with_search()와 같은 입력·출력. 흐름만 그래프로 돈다.

    on_progress를 주면 검색기에 넘기고 판정 기록(JUDGING·JUDGED)도 기존과 같은 순서로 남긴다.
    deadline이 지나 멈추면 None을 돌려준다 (완료 통지를 보내지 않는다. 백엔드가 시간 초과로 실패 처리한다).
    previous_run_id(재시도 전 실행)와 checkpointer를 주면 같은 기준일·활성 색인의 검색 응답을 이어 쓴다.
    planner·search_with는 build_review_graph 참고 (계획 단계, 기본 꺼짐).
    trace(dict)를 주면 측정용으로 재검색 루프 기록(retryLog)·쓴 방법(retryMethods)·계획(plan)·검색 OpenAI 수·
    판정에 넘긴 법령 근거 chunkId(legalChunkIds)를 채운다.
    완료 통지 본문은 바꾸지 않는다.
    """
    seen: dict = {}
    wrapped = judge if on_progress is None else _progress_judge(judge, on_progress, seen)
    graph = build_review_graph(job, search, wrapped, supplement=supplement, on_progress=on_progress,
                               checkpointer=checkpointer, deadline=deadline, planner=planner,
                               search_with=search_with, retry=retry, hop=hop)
    config = thread_config(job) if checkpointer is not None else None
    day = as_of or datetime.now(KST).date()
    start: ReviewState = {"as_of": day.isoformat()}
    if checkpointer is not None and previous_run_id and not _attachments_unsupported(job):
        request = retrieval_request(job, day)
        if (found := reusable_search(checkpointer, previous_run_id, day, active_index_version, request)) is not None:
            payload, events = found
            logger.info("재시도 전 실행의 검색 결과를 이어 씁니다 runId=%s 이전 runId=%s 진행 기록=%d건",
                        job.run_id, previous_run_id, len(events))
            start |= {"request": request, "payload": payload, "reused_from": previous_run_id, "search_events": events}
            if on_progress is not None:
                _replay(on_progress, events)  # 화면이 첫 실행과 같은 경로를 그리도록
    state = graph.invoke(start, config)
    if trace is not None:
        trace.update({"retryLog": state.get("retry_log", []), "retryMethods": state.get("retry_methods", []),
                      "plan": state.get("plan"), "openaiCalls": state.get("openai_calls", 0),
                      "legalChunkIds": legal_chunk_ids(state.get("payload") or {}),
                      "timedOut": bool(state.get("timed_out"))})
    if state.get("timed_out"):
        return None
    completion = state["completion"]
    if on_progress is not None:
        _emit_judged(on_progress, completion, seen.get("prediction"), seen.get("started", False))
    return completion
