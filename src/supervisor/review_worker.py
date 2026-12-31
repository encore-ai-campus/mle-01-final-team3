"""지정된 Agent 심의 작업 한 건을 처리하고 완료 통지를 전송한다.

--serve를 주면 끝나지 않고, 검색기를 한 번만 준비한 뒤 표준 입력으로 받은 runId를 차례로 처리한다
(queue_worker --resident가 쓴다. 한 건의 처리 과정은 같다).
"""

import argparse
import contextlib
import json
import logging
import os
import re
import sys
import time
import traceback
from collections.abc import Callable
from functools import partial
from pathlib import Path
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from src.guardrail.job_guard import INVALID_MODE, JobGuard
from src.guardrail.security_model import reload_threshold
from src.guardrail.output_privacy import OutputPrivacyError, protect_report

from .progress_sink import ProgressSink
from .experiment_options import PROMPT_VARIANTS, SUPPLEMENT_MODES, R3bSupplement
from .fixed_review import SYSTEM_PROMPT, Judge, ModelUnavailable, evaluate, failure, judge_with_http
from .retrieval_evidence import Search, confirmed_product_facts, evaluate_with_search
from .fv_completion import enabled as fv18_enabled, suggestion_proof
from . import worker_ready
from .review_jobs import InvalidJobInput, ReviewJob, ReviewJobStore, job_database_url
from .step_timing import StepTimer
from .suggestion import (SUGGEST_SYSTEM_PROMPT, Suggester, SuggestionCheck, _excluded_reason,
                         _rule_violation, candidate_exclusion_reason, default_final_check, evaluate_suggestion,
                         final_check_enabled, suggest_with_http, SYSTEM_FAILURES)
from .suggestion_info import NEEDED_INFO, run_final_check, skipped_info

from .chatbot_adapter import ChatbotAdapter
from .chatbot_agent import (CHATBOT_PROMPTS, DEFAULT_MODEL as CHATBOT_MODEL, ChatbotAgent, CheckFailed,
                            Generator, openai_generator, streaming_drafts)


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SNAPSHOT = ROOT / "data" / "agent_contract" / "natural_honey_fixed_evidence.json"
logger = logging.getLogger(__name__)
# 워커 실행 방식 이름. Langfuse에서 방식별 시간을 비교할 때 쓴다
PER_JOB = "worker:per-job"    # 작업마다 프로세스를 새로 띄운다
RESIDENT = "worker:resident"  # 프로세스 하나가 계속 처리한다 (--serve)
REPLY = "@@review-worker "    # --serve가 표준 출력에 결과를 알리는 줄의 앞부분. 뒤에 [runId, 종료 코드] JSON이 온다
# 검색기 모듈은 무거워 live에서만 불러오므로 이름만 여기 둔다 (search_evidence.LEGAL_STRATEGIES와 같음을 테스트로 확인)
LEGAL_STRATEGIES = ("v7.1", "guarded_v8", "guarded_v9", "guarded_v10", "guarded_v11", "guarded_v12", "guarded_v13",
                    "guarded_v14", "guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18",
                    "guarded_v18_vllm")
DEFAULT_LEGAL_STRATEGY = "guarded_v17_llm"


def _no_suggester(job: ReviewJob):
    raise ModelUnavailable


def _is_state_conflict(exc: httpx.HTTPStatusError) -> bool:
    """백엔드의 409 STATE_CONFLICT인지. 다른 409나 형식이 다른 응답은 해당하지 않는다."""
    if exc.response.status_code != 409:
        return False
    try:
        error = exc.response.json().get("error")
    except (ValueError, AttributeError):
        return False
    return isinstance(error, dict) and error.get("code") == "STATE_CONFLICT"


def _open_sink(progress, run_id: str) -> ProgressSink | None:
    """진행 기록 통로를 열고 ACCEPTED를 남긴다. 못 열어도 심의는 그대로 한다."""
    if progress is None:
        return None
    try:
        sink = progress(run_id)
        if sink is not None:
            sink.emit("ACCEPTED")
        return sink
    except Exception as exc:  # noqa: BLE001
        logger.warning("진행 기록을 보내지 않습니다 runId=%s error_type=%s", run_id, type(exc).__name__)
        return None


# 시간 제한으로 통지 없이 끝냈다는 표시. 참으로 평가되어 "처리함"으로 다룬다 (큐는 다음 작업으로 넘어간다)
EXPIRED = "EXPIRED"


def _expire(store: ReviewJobStore, run_id: str) -> str:
    """시간 제한이 지난 작업을 통지 없이 끝낸다. 보낼 통지가 없으므로(payload 없음) 큐가 다시 집지 않는다."""
    if not store.mark_completed(run_id, "FAILED", None):
        raise RuntimeError("심의 실행 결과를 저장하지 못했습니다.")
    return EXPIRED


_SHA256 = re.compile(r"[0-9a-f]{64}")


def _without_fixed_notices(suggestion: dict | None) -> dict | None:
    """부족한 정보 안내 중 서비스가 정해 둔 행(NEEDED_INFO)을 뺀 사본. 모델이 쓴 글이 아니라서 지시문 노출로 읽지 않는다."""
    if not suggestion or not suggestion.get("neededInfo"):
        return suggestion
    fixed = [{"code": code, "label": label, "reason": reason} for code, (label, reason) in NEEDED_INFO.items()]
    return {**suggestion, "neededInfo": [row for row in suggestion["neededInfo"] if row not in fixed]}


def _check_completion_privacy(completion: dict) -> dict:
    """Reject a successful completion if sending it unchanged would expose sensitive data."""
    if completion.get("runStatus") != "SUCCEEDED":
        return completion
    try:
        for key, prompt in (("report", SYSTEM_PROMPT), ("suggestion", SUGGEST_SYSTEM_PROMPT),
                            ("suggestion", CHATBOT_PROMPTS), ("reply", "")):
            value = _without_fixed_notices(completion.get(key)) if key == "suggestion" else completion.get(key)
            if protect_report(value, prompt=prompt) != value:
                raise OutputPrivacyError
        records = [{key: value for key, value in record.items() if key != "textHash" or not _SHA256.fullmatch(value)}
                   for record in completion.get("claimRecords") or []]  # 해시 속 숫자열을 전화·카드번호로 읽지 않는다
        if protect_report(records) != records:
            raise OutputPrivacyError
    except OutputPrivacyError:
        return {"schemaVersion": completion["schemaVersion"], "reviewId": completion["reviewId"],
                "runStatus": "FAILED", "error": failure("INVALID_MODEL_OUTPUT")}
    return completion


def _may_show(text: str) -> bool:
    """검증을 통과한 추천 문구를 완료 통지 전에 화면으로 보내도 되는가. 완료 통지와 같은 출력 검사를 쓴다."""
    probe = {"schemaVersion": "1.0", "reviewId": "", "runStatus": "SUCCEEDED", "suggestion": {"text": text}}
    try:
        return _check_completion_privacy(probe) is probe
    except Exception:  # noqa: BLE001 - 검사하지 못한 문구는 보내지 않는다
        return False


def run_one(store: ReviewJobStore, run_id: str, snapshot: Path | None, judge: Judge,
            notify: Callable[[str, dict], None], search: Search | None = None,
            suggest: Suggester | None = None, supplement=None,
            progress: Callable[[str], ProgressSink | None] | None = None, use_graph: bool = False,
            checkpointer=None, run_timeout: float | None = None, planner=None, search_with=None,
            retry=None, hop=None, suggest_check: SuggestionCheck | None = None, suggest_attempts: int = 2,
            chatbot_generator: Generator | None = None, input_guard=None,
            active_index_version: str | None = None, confirmed_facts=None, suggest_final_check=None) -> bool | str:
    """작업 한 건을 단계별로 처리하고 완료 통지를 보낸다.

    - AI_SCREENING·RA_RECHECK: search(검색기 함수)를 주면 검색기로, 아니면 snapshot 고정 근거 파일로 판정 → report
    - RA_SUGGEST: suggest(추천 모델)로 추천 문구 생성 → suggestion. 만든 문구는 suggest_check(재심의와 같은 검색·판정)로
      반드시 검증하고, 통과한 문구만 보낸다 (처음 생성 포함 최대 suggest_attempts번, suggestion.evaluate_suggestion).
      suggest_check가 없으면 문구를 보내지 않고 실패한다
      chatbot_generator를 주면 suggest 대신 챗봇 Agent(chatbot_agent)가 문구를 최대 3개 만든다
      confirmed_facts(job → CONFIRMED 제품 사실)를 주면 추천 최종 검사를 켠 경우 효능 근거로 쓴다
    저장해 둔 완료 통지가 있으면 모델을 부르지 않고 그 통지를 그대로 다시 보낸다.
    progress(runId → ProgressSink)를 주면 AI_SCREENING·RA_RECHECK 검색 심의의 진행 기록을 보낸다.
    기록은 완료 통지 전에 모두 보낸다(최대 5초). 기록 전송 실패는 심의 결과에 영향을 주지 않는다.
    use_graph=True면 검색 심의를 LangGraph 그래프(review_graph.evaluate_with_graph)로 돌린다. 입력·결과는 같다.
    checkpointer(그래프일 때만)를 주면 단계마다 State를 저장하고, 재시도면 이전 실행의 검색 결과를 이어 쓴다.
    run_timeout(초)을 주면 백엔드 시간 제한에 맞춘다: 접수 뒤 그만큼 지난 작업은 시작하지 않고, 그래프는 도중에 멈춘다.
    이때는 완료 통지를 보내지 않는다 (백엔드가 이미 시간 초과로 실패 처리했거나 곧 처리한다). 작업표에는 FAILED로 남긴다.
    planner(job → 계획)·search_with(전략 → 검색기)는 그래프일 때만 쓴다 (계획 단계, review_plan).
    input_guard(job → guardrail.job_guard.GuardDecision)를 주면 판정·추천·검색 전에 입력을 검사한다.
    BLOCK·ERROR면 모델을 부르지 않고 실패 통지(GUARDRAIL_*)를 보내고, NEUTRALIZE면 조작 지시를 뺀 사본으로 진행한다.
    suggest_final_check(작업, 문구 → 걸린 문제 목록)를 주면 그 검사를, 없으면 AGENT_SUGGEST_FINAL_CHECK=rules일 때
    가드레일 규칙 최종 검사(check_suggestion)를 추천 문구 재심의 전에 한다.
    모든 후보가 필요한 제품 정보의 누락만으로 빠지면 NEEDS_INFO로 안내한다 (suggestion_info). 없으면 지금과 같다.
    """
    completion = store.pending_completion(run_id)
    if completion is not None:
        checked = _check_completion_privacy(completion)
        if checked is not completion:
            store.replace_rejected_report(run_id, completion, checked)
            completion = store.pending_completion(run_id)
            if completion is None:
                return True
            if completion.get("runStatus") != "FAILED":
                return False
    if completion is None:
        try:
            job = store.claim_review(run_id)
        except InvalidJobInput as exc:
            # 접수 검증 전에 저장된 작업. 어느 값도 고르지 않고 실패로 알린다 (재시도하면 백엔드가 필드를 하나로 새로 만든다)
            logger.warning("저장된 작업의 입력이 접수 검증을 통과하지 못해 처리하지 않습니다 runId=%s reason=%s", run_id, exc)
            completion = {"schemaVersion": exc.payload.get("schemaVersion", "1.0"),
                          "reviewId": exc.payload.get("reviewId"), "runStatus": "FAILED",
                          "error": failure("INTERNAL_ERROR")}
            if not store.mark_completed(run_id, "FAILED", completion):
                raise RuntimeError("심의 실행 결과를 저장하지 못했습니다.") from exc
            return run_one(store, run_id, snapshot, judge, notify)  # 저장한 통지를 보낸다
        if job is None:
            return False
        original_job, original_text = job, job.text

        elapsed = store.elapsed_seconds(run_id) if run_timeout is not None else None
        if elapsed is not None and elapsed >= run_timeout:
            logger.warning("시간 제한이 지난 작업을 건너뜁니다 runId=%s 접수 후 %.0f초 (제한 %.0f초)",
                           run_id, elapsed, run_timeout)
            return _expire(store, run_id)
        guarded = None
        decision = (input_guard or JobGuard(mode="rules").check)(job)
        logger.info("입력 가드레일 runId=%s stage=%s %s", run_id, job.stage,
                    json.dumps(decision.log_fields(), ensure_ascii=False))
        if decision.outcome in ("BLOCK", "ERROR"):
            # 검사를 건너뛰고 진행하지 않는다. 보고서를 만들지 않고 실패로만 남긴다 (백엔드가 화면 문구를 정한다)
            guarded = {"schemaVersion": job.schema_version, "reviewId": job.review_id, "runStatus": "FAILED",
                       "error": decision.error}
        else:
            job = decision.job  # NEUTRALIZE: 판정·추천·검색에는 조작 지시를 뺀 사본만 넘긴다
        if guarded is not None:
            completion = guarded
        elif job.stage == "RA_SUGGEST":
            try:
                facts = confirmed_facts(job) if confirmed_facts is not None and final_check_enabled() else []
            except Exception as error:
                if not fv18_enabled():
                    raise
                logger.warning("추천의 제품 사실 조회 실패 error_type=%s", type(error).__name__)
                facts = None
            # 규칙 최종 검사: 직접 넘긴 것이 우선, 없으면 AGENT_SUGGEST_FINAL_CHECK=rules일 때 가드레일 규칙 (기본 꺼짐)
            final_check = suggest_final_check or default_final_check(facts or [])
            hff_facts = (facts or []) if job.product_category == "HEALTH_FUNCTIONAL_FOOD" else []
            if chatbot_generator is not None:
                sink = _open_sink(progress, run_id)

                def verify(candidate, request, context):
                    if _rule_violation(candidate.text):
                        return False, "추천 문구에 허용되지 않는 요청이나 지시가 있습니다."
                    if reason := candidate_exclusion_reason(job, candidate.text, facts or [], final_check=False):
                        return False, reason
                    if problems := run_final_check(final_check, job, candidate.text, hff_facts):
                        return False, "", problems  # 사유 문구는 ChatbotAgent가 문제 목록으로 정한다
                    if suggest_check is None:  # 검증하지 못한 문구는 보내지 않는다
                        return False, "추천 문구를 검증할 수 없어 보여 드리지 않습니다."
                    checked = suggest_check(job, candidate.text)
                    report = checked.get("report") if checked.get("runStatus") == "SUCCEEDED" else None
                    if report is None:
                        code = (checked.get("error") or {}).get("code") or "INTERNAL_ERROR"
                        if code in SYSTEM_FAILURES:  # 자체 추천 경로와 같은 기준: 장애는 부적합이 아니라 실패다
                            raise CheckFailed(code)
                        return False, "판정 근거를 찾지 못해 검증하지 못한 문구가 있습니다."
                    if report.get("decision") == "SUITABLE":
                        return True, ""
                    return False, _excluded_reason(report)

                def official_rewrite(text, seen):
                    from src.guardrail import official_claim, registered
                    return official_claim.rewrite(text, hff_facts, registered.product_of(
                        job.title, job.main_ingredients, job.additional_product_info, category=job.product_category, own_copy=job.text), seen)

                adapter = ChatbotAdapter(ChatbotAgent(
                    chatbot_generator, verify,
                    timeout_seconds=run_timeout or 180.0,
                    regeneration_budget_seconds=min(90.0, run_timeout or 90.0),
                    max_rounds=max(1, min(suggest_attempts, 2)),  # 처음 생성 포함 최대 2회 (팀 결정)
                    rewrite=official_rewrite if fv18_enabled() and hff_facts and "APPROVED_FUNCTION" not in skipped_info(job) else None,
                ))
                suggest_progress = {"SUGGEST_WRITING": 0, "SUGGEST_CHECKING": 0}
                def send_suggest_progress(_run_id, step):
                    if sink is None:
                        return
                    if step == "SUGGEST_ANALYZING":
                        sink.emit(step, "STARTED", data={"expressions": []})
                    elif step == "SUGGEST_WRITING":
                        suggest_progress[step] = 3
                        sink.emit(step, "STARTED", data={"count": 3})
                    elif step == "SUGGEST_CHECKING":
                        for current in range(1, 4):
                            sink.emit(step, "STARTED", data={"current": current, "total": 3})
                written = 0

                def send_drafts(drafts):
                    # 만드는 중인 문구는 검증 전이라 원문을 보내지 않고 몇 개째인지만 알린다 (SSE)
                    nonlocal written
                    if len(drafts) != written:
                        written = len(drafts)
                        sink.emit("SUGGEST_DRAFT", "STARTED", data={"count": written})

                def send_check(current, text, result):
                    # 문구 하나를 검사할 때마다: 검사 중 → 통과·제외. 원문은 통과한 문구만 보낸다
                    shown = {"text": text} if result == "PASSED" and _may_show(text) else {}
                    sink.emit("SUGGEST_CHECKING", "STARTED" if result == "CHECKING" else "DONE",
                              data={"current": current, "total": 3, "result": result, **shown})
                try:
                    if sink is not None:
                        with streaming_drafts(send_drafts, send_check):
                            completion = adapter.run_job(job, run_id=run_id, send_progress=send_suggest_progress, product_facts=hff_facts)
                    else:
                        completion = adapter.run_job(job, run_id=run_id, send_progress=None, product_facts=hff_facts)
                finally:
                    if sink is not None:
                        sink.close()
            else:
                completion = evaluate_suggestion(job, suggest or _no_suggester, check=suggest_check,
                                                 max_attempts=suggest_attempts, product_facts=facts or [],
                                                 final_check=final_check)
            completion = suggestion_proof(job, facts, completion)
        elif search:
            sink = _open_sink(progress, run_id)
            options = {"on_progress": sink} if sink is not None else {}
            flow = evaluate_with_search
            if use_graph:  # langgraph는 그래프를 켰을 때만 불러온다 (백엔드 CI 환경에는 없다)
                from .review_graph import evaluate_with_graph as flow
                if elapsed is not None:
                    options["deadline"] = time.monotonic() + run_timeout - elapsed
                if checkpointer is not None:
                    options["checkpointer"] = checkpointer
                    # 지문은 접수한 원본으로 남는다. 정제 사본으로 찾으면 지시를 뺀 작업은 이전 실행을 못 찾는다
                    options["previous_run_id"] = store.previous_attempt(original_job)
                    options["active_index_version"] = active_index_version
                if planner is not None:
                    options["planner"] = planner
                    if search_with is not None:
                        options["search_with"] = search_with
                    if retry is not None:  # 재검색 루프 (AGENT_REVIEW_RETRY=on). 안전장치 대신 돈다
                        options["retry"] = retry
                        options["hop"] = hop
            try:
                completion = flow(job, search, judge, supplement=supplement, **options)
            finally:
                if sink is not None:
                    sink.close()
            if completion is None:  # 그래프가 시간 제한으로 멈췄다
                return _expire(store, run_id)
        else:
            completion = evaluate(job, snapshot, judge)
        report = completion.get("report")
        if report is not None:
            # Check the actual review copy even when the backend would reconstruct it from the original.
            completion["report"] = {**report, "reviewedText": job.text}
        completion = _check_completion_privacy(completion)
        if report is not None and completion["runStatus"] == "SUCCEEDED" and job.text == original_text:
            del completion["report"]["reviewedText"]
        if not store.mark_completed(run_id, completion["runStatus"], completion):
            raise RuntimeError("심의 실행 결과를 저장하지 못했습니다.")

    try:
        notify(run_id, completion)
    except httpx.HTTPStatusError as exc:
        if _is_state_conflict(exc):
            # 백엔드가 이미 확정한 실행(예: 180초 타임아웃 실패). 늦은 결과는 버려도 손해가 없으므로
            # 전송 완료로 표시하고 다음 건으로 넘어간다. 그대로 두면 같은 건을 계속 재전송하며 워커가 멈춘다
            logger.warning("늦은 결과를 버립니다 runId=%s 원인=백엔드가 이미 확정한 실행(409 STATE_CONFLICT)", run_id)
            store.mark_delivered(run_id)
            return True
        if exc.response.status_code != 422 or completion["runStatus"] != "SUCCEEDED":
            raise
        # 백엔드 검증(422)을 통과하지 못한 결과를 기존 실패 통지로 바꾼다.
        logger.warning("심의 실패 runId=%s code=INVALID_MODEL_OUTPUT 원인=백엔드 422", run_id)
        rejected = {
            "schemaVersion": completion["schemaVersion"], "reviewId": completion["reviewId"], "runStatus": "FAILED",
            "error": failure("INVALID_MODEL_OUTPUT"),
        }
        store.replace_rejected_report(run_id, completion, rejected)
        pending = store.pending_completion(run_id)
        if pending is not None:
            notify(run_id, pending)
    store.mark_delivered(run_id)
    return True


def _strategy_switch(service, search, configured: str):
    """계획이 고른 전략으로 찾는 검색기를 만든다. guarded_v17 ↔ guarded_v17_llm만 바꿀 수 있다 (같은 준비물을 쓴다)."""
    from .review_plan import SWITCHABLE_STRATEGIES

    def search_with(strategy: str):
        if strategy == configured or configured not in SWITCHABLE_STRATEGIES or strategy not in SWITCHABLE_STRATEGIES:
            return search

        def switched(request, **kwargs):
            service.legal_strategy = strategy
            try:
                return search(request, **kwargs)
            finally:
                service.legal_strategy = configured
        return switched
    return search_with


# 외부 LLM(OpenAI)을 부르는 검색 전략 → 같은 준비물로 바꿀 수 있는 외부 호출 없는 전략
EXTERNAL_LLM_STRATEGIES = {"guarded_v17_llm": "guarded_v17"}


def _internal_search(service, search, configured: str):
    """외부 LLM을 부르지 않는 검색기. 설정 전략이 외부 LLM을 쓰면 검색하는 동안만 규칙 전략으로 바꾼다."""
    internal = EXTERNAL_LLM_STRATEGIES.get(configured)
    if internal is None:
        return search

    def internal_search(request, **kwargs):
        service.legal_strategy = internal
        try:
            return search(request, **kwargs)
        finally:
            service.legal_strategy = configured
    return internal_search


def _on(name: str) -> bool:
    return os.environ.get(name, "off").strip().lower() == "on"


def _test_failure_run_id(store: ReviewJobStore) -> str:
    """테스트 전용 큐에서 지정한 단일 실행에만 판정 실패를 주입한다."""
    run_id = os.environ.get("AGENT_TEST_FAIL_RUN_ID", "").strip()
    if run_id and getattr(store, "queue_schema", None) != "agent_test_queue":
        raise RuntimeError("Failure injection requires the agent_test_queue schema")
    return run_id


def _run_timeout(parser: argparse.ArgumentParser) -> float | None:
    value = os.environ.get("AGENT_RUN_TIMEOUT_SECONDS", "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        parser.error(f"AGENT_RUN_TIMEOUT_SECONDS는 초 단위 숫자여야 합니다: {value!r}")
    if seconds <= 0:
        parser.error("AGENT_RUN_TIMEOUT_SECONDS는 0보다 커야 합니다.")
    return seconds


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", nargs="?")
    parser.add_argument("--serve", action="store_true", help="계속 떠서 표준 입력의 runId를 처리한다 (queue_worker --resident용)")
    parser.add_argument("--search", choices=("fixed", "live"), default="live",
                        help="fixed: --snapshot 고정 근거 파일로 판정, live: 검색기 search_evidence()로 근거를 찾아 판정")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--index-version", help="live에서 쓸 색인 버전. 없으면 검색기가 완성된 전체 색인 중 최신을 고른다")
    parser.add_argument("--retriever", choices=("fused", "neo4j_fused"), default=None,
                        help="neo4j_fused(기본): 공식 VectorCypherRetriever + 기존 BM25 / fused: 기존 dense + BM25")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--legal-strategy", choices=LEGAL_STRATEGIES, default=None,
                        help="live 법령 근거 검색 전략. 없으면 SEARCH_LEGAL_STRATEGY, 그것도 없으면 "
                             f"{DEFAULT_LEGAL_STRATEGY}(규칙 + OpenAI 의심 조항). OpenAI로 광고 문구를 보내지 않으려면 "
                             "guarded_v18(같은 규칙, 전송 없음) 또는 guarded_v17, 이전 운영 방식으로 되돌리려면 guarded_v8")
    parser.add_argument("--prompt-variant", choices=PROMPT_VARIANTS, default="baseline",
                        help="실험 옵션. baseline(기본): 운영 판정 프롬프트 그대로, cot: 단계별 근거 검토 지시를 덧붙임")
    parser.add_argument("--supplement", choices=SUPPLEMENT_MODES, default="off",
                        help="실험 옵션(live 검색에서만). off(기본): 보완 검색 없음, "
                             "r3b: 최초 근거에서 R3b 근거 부족이면 annex_item_search를 최대 1회 호출해 병합")
    args = parser.parse_args()
    if args.serve == bool(args.run_id):
        parser.error("run_id와 --serve 중 하나만 지정하세요.")
    if args.supplement != "off" and args.search != "live":
        parser.error("--supplement는 --search live에서만 쓸 수 있습니다.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # 우선순위: 프로세스 환경변수 → .env → 코드 기본값. queue_worker는 .env를 읽기 전의 환경을 넘기므로
    # 상주 워커가 다시 뜨면 바뀐 .env를 읽고, 직접 실행해도 같은 값이 적용된다
    load_dotenv(args.env_file)
    reload_threshold()

    token = os.environ.get("AGENT_TOKEN")
    if not token:
        parser.error("AGENT_TOKEN이 필요합니다.")
    if not os.environ.get("AGENT_DATABASE_URL"):
        parser.error("AGENT_DATABASE_URL이 필요합니다. 접수 서버와 같은 Agent 전용 DB를 지정하세요.")

    if args.serve:
        return _serve(parser, args, token)
    timer = StepTimer(args.run_id, PER_JOB)
    with timer.step("작업표 연결"):
        store = ReviewJobStore(job_database_url())
    try:
        return _process(parser, args, token, store, timer)
    finally:
        timer.finish(lambda run_id: store.elapsed_seconds(run_id))  # 완료 통지가 끝난 뒤라 심의 시간에 들어가지 않는다


def _strategy(args: argparse.Namespace) -> str:
    return args.legal_strategy or os.environ.get("SEARCH_LEGAL_STRATEGY") or DEFAULT_LEGAL_STRATEGY


def _retriever(args: argparse.Namespace) -> str:
    # 운영 기본 neo4j_fused (2026-12-20 결정: 광고 78건에서 fused와 결과 78/78 동일, Neo4j 장애 때는
    # SEARCH_NEO4J_FALLBACK=on(기본)으로 기존 검색 대체). 되돌리려면 SEARCH_RETRIEVER=fused
    return args.retriever or os.environ.get("SEARCH_RETRIEVER") or "neo4j_fused"


def _prewarm(args: argparse.Namespace, checkpointer: Callable) -> None:
    """첫 심의가 기다리지 않게 미리 준비한다. 실패하면 심의할 때 다시 준비하고, 그때도 안 되면 그 작업이 실패한다."""
    started = time.monotonic()
    try:
        if args.search == "live":
            from src.retrieval.search_evidence import initialize_search

            initialize_search(args.index_version, graph_expansion=True, legal_strategy=_strategy(args),
                              retriever=_retriever(args))
            if _on("AGENT_REVIEW_GRAPH"):
                from . import review_graph  # noqa: F401 - langgraph를 미리 불러온다
                if _on("AGENT_CHECKPOINT"):
                    checkpointer()
        logger.info("심의 준비를 마쳤습니다 %.1f초", time.monotonic() - started)
    except Exception as exc:  # noqa: BLE001
        logger.warning("심의를 미리 준비하지 못했습니다 error=%s", type(exc).__name__)


def _job_guard():
    """입력 가드레일 (AGENT_INPUT_GUARD: off 기본 | model | rules). 꺼져 있으면 None. 분류기는 처음 검사할 때 올린다.

    그 밖의 값이면 모든 작업을 GUARDRAIL_ERROR로 끝내는 가드를 돌려준다 (None이면 규칙만으로 처리되므로)."""
    from src.guardrail.job_guard import guard_mode
    from src.guardrail.service_guard import ServiceGuard

    mode = guard_mode()
    return None if mode == "off" else ServiceGuard(mode=mode)  # model이면 칸을 이어 읽는 검사까지, 아니면 JobGuard와 같다


def _prewarm_guard(job_guard) -> None:
    """입력 보안 분류기를 미리 올린다. 실패해도 워커는 뜨고, 그 뒤 작업은 검사할 때 다시 올려 보고 안 되면 GUARDRAIL_ERROR로 끝난다.

    워커가 떠 있어도 분류기를 쓰지 못하면 준비 상태는 실패로 남는다 (worker_ready, Docker healthcheck)."""
    if job_guard is None:
        logger.info("입력 가드레일 규칙 검사 사용 (보안 분류기 비활성)")
        return
    if job_guard.mode == INVALID_MODE:
        logger.error("입력 가드레일 설정 오류: 작업을 GUARDRAIL_ERROR로 끝냅니다")
        return
    started = time.monotonic()
    try:
        job_guard.prewarm()
        logger.info("입력 가드레일을 준비했습니다 mode=%s %.1f초", job_guard.mode, time.monotonic() - started)
    except Exception as exc:  # noqa: BLE001
        logger.warning("입력 보안 분류기를 미리 올리지 못했습니다 error=%s", type(exc).__name__)


def _serve(parser: argparse.ArgumentParser, args: argparse.Namespace, token: str) -> int:
    """표준 입력에서 runId(JSON 문자열)를 한 줄씩 받아 처리한다. 입력이 닫히면 끝낸다."""
    from .checkpoints import KeptCheckpointer

    reply, sys.stdout = sys.stdout, sys.stderr  # 안내 문구가 결과 줄과 섞이지 않게 한다
    checkpointer = KeptCheckpointer(os.environ["AGENT_DATABASE_URL"])
    job_guard = _job_guard()
    worker_ready.write(False, worker_ready.STARTING)
    try:
        store = ReviewJobStore(job_database_url())
        _prewarm(args, checkpointer)
        _prewarm_guard(job_guard)
        ready = worker_ready.report(job_guard)
        for line in sys.stdin:
            args.run_id = json.loads(line)
            timer = StepTimer(args.run_id, RESIDENT)
            try:
                code = _process(parser, args, token, store, timer, checkpointer, job_guard)
            except SystemExit as exc:  # parser.error
                code = exc.code if isinstance(exc.code, int) else 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("심의 처리 중 오류 runId=%s error_type=%s\n%s", args.run_id, type(exc).__name__,
                               "".join(traceback.format_tb(exc.__traceback__)))
                code = 1
            finally:
                timer.finish(store.elapsed_seconds)
            ready = worker_ready.refresh(job_guard, ready)  # 모델 파일을 채우면 다음 작업 뒤에 준비됨으로 바뀐다
            print(REPLY + json.dumps([args.run_id, code]), file=reply, flush=True)
    except KeyboardInterrupt:
        return 130
    finally:
        checkpointer.close()
        sys.stdout = reply
    return 0


def _search_summary(result, *args, **kwargs) -> dict:
    """근거 검색 단계 요약 (Langfuse 단계 metadata). 검색 원문은 넣지 않는다."""
    results = result.results or []
    legal = (result.targetStatuses or {}).get("LEGAL_PROVISION")
    return {"status": result.status, "evidenceCount": len(results),
            "legalEvidenceCount": sum(1 for item in results if item.evidenceType == "LEGAL_PROVISION"),
            "legalStatus": legal.status if legal is not None else None,
            "failureCode": getattr(result.failure, "code", None)}


def _judge_summary(prediction, *args, **kwargs) -> dict:
    """판정 모델 호출 단계 요약. 판정 이유 문장은 넣지 않는다."""
    return {"decision": prediction.decision, "violationCode": prediction.violation_code,
            "citedLawCount": len(prediction.evidence_ids), "citedCaseCount": len(prediction.case_ids)}


def _completion_summary(payload: dict) -> dict:
    """완료 통지 본문 요약: 최종 상태·판정·실패 코드·법무 검토 필요 표시."""
    report = payload.get("report") or {}
    findings = report.get("findings") or []
    flags = report.get("legalCheckFlags") or []
    return {"runStatus": payload.get("runStatus"), "errorCode": (payload.get("error") or {}).get("code"),
            "decision": report.get("decision"),
            "violationCode": findings[0].get("violationCode") if findings else None,
            "sourceCount": sum(len(item.get("sources") or []) for item in findings) if findings else None,
            "legalCheck": "Y" if flags else ("N" if report else None),
            "legalCheckRules": ",".join(str(flag.get("rule")) for flag in flags) or None}


def _process(parser: argparse.ArgumentParser, args: argparse.Namespace, token: str, store: ReviewJobStore,
             timer: StepTimer, checkpointer: Callable | None = None, job_guard=None) -> int:
    """작업 한 건. checkpointer(계속 떠 있을 때)를 주면 그 연결을 다시 쓰고, 없으면 새로 열었다 닫는다.
    job_guard(계속 떠 있을 때)를 주면 올려 둔 입력 보안 분류기를 다시 쓰고, 없으면 설정을 읽어 새로 만든다 (꺼져 있으면 규칙 검사만)."""
    # 추천 문구 최종 검증: 처음 생성 포함 최대 생성 횟수. 팀 결정 2 (1이면 다시 만들지 않지만 검증은 한다. 2보다 크게 줄 수 없다)
    test_failure_run_id = _test_failure_run_id(store)
    suggest_attempts = int(os.environ.get("AGENT_SUGGEST_CHECK_ATTEMPTS", "2"))
    search: Search | None = None
    active_index_version = None
    supplement = None
    planner = search_with = retry = hop = None
    with timer.step("작업 상태 확인"):
        resend = args.search == "live" and store.pending_completion(args.run_id) is not None
        queued_stage = store.queued_stage(args.run_id) if args.search == "live" and not resend else None
    timer.stage = queued_stage
    if resend:
        # 저장한 완료 통지를 다시 보내기만 하므로 검색기(모델·색인)를 준비하지 않는다
        timer.skip = True  # 심의가 아니라서 걸린 시간 비교에 섞지 않는다
        logger.info("저장한 완료 통지를 재전송합니다 runId=%s. 검색기는 준비하지 않습니다.", args.run_id)
    elif args.search == "live":
        # 검색기는 모델·색인 의존성이 커서 live에서만 불러온다. 준비 실패는 작업을 건드리기 전에 알린다
        try:
            with timer.step("검색 코드 불러오기"):
                from src.retrieval.search_evidence import initialize_search, search_evidence
        except ImportError as exc:
            parser.error(f"검색기 의존성이 없습니다({exc.name}). 루트 환경에서 `uv run python -m src.supervisor.review_worker`로 실행하세요.")
        strategy = _strategy(args)
        if strategy == "guarded_v17_llm" and not os.environ.get("OPENAI_API_KEY"):
            logger.warning("OPENAI_API_KEY가 없어 LLM 의심 조항 없이 규칙만으로 검색합니다.")
        if strategy == "guarded_v18_vllm" and not os.environ.get("AGENT_MODEL_BASE_URL"):
            logger.warning("AGENT_MODEL_BASE_URL이 없어 팀 모델 의심 조항 없이 규칙만으로 검색합니다.")
        try:
            with timer.step("검색기 준비 (모델·색인)"):
                service = initialize_search(args.index_version, graph_expansion=True, legal_strategy=strategy,
                                            retriever=_retriever(args))
        except Exception as exc:  # noqa: BLE001 - SearchFailure, 모델 미설치(OSError) 등
            code = getattr(getattr(exc, "error", None), "code", type(exc).__name__)
            print(f"검색기를 준비하지 못했습니다 ({code}): {type(exc).__name__}. 작업은 처리하지 않았습니다.")
            return 1
        search = search_evidence = timer.wrap("근거 검색", search_evidence, _search_summary)
        active_index_version = service.active_index_version
        # 추천 문구 최종 검증은 외부 LLM을 부르지 않는 검색으로 한다 (guarded_v17_llm이면 같은 준비물의 규칙 전략 guarded_v17)
        check_search = _internal_search(service, search_evidence, strategy)
        if args.supplement == "r3b":
            supplement = R3bSupplement(service.annex_items)
        if _on("AGENT_REVIEW_PLAN") and _on("AGENT_REVIEW_GRAPH"):
            # 계획 단계 (plan-v1: A. 추가 근거 확인). 계획이 켜면 쓸 수 있게 보완 검색을 준비한다
            from .review_plan import plan_review
            if supplement is None:
                supplement = R3bSupplement(service.annex_items)
            planner = partial(plan_review, configured_strategy=strategy, supplement_available=True)
            search_with = _strategy_switch(service, search_evidence, strategy)
            if _on("AGENT_REVIEW_RETRY"):
                # 판정 전 재검색 루프 (반복 추론 루프). 켜면 안전장치(rescue) 대신 돈다 (review_retry)
                # 찾은 법령 조항에서 3홉 인용 조항 확장(비OpenAI, 연쇄), 법령 0건이면 LLM 보조 전략(OpenAI, llmAllowed일 때만)
                from .review_retry import make_hop_augmenter, policy_from_env
                retry = policy_from_env()
                hop_lookup = partial(service.hop_items, filter_hubs=True) if _on("AGENT_REVIEW_RETRY_HUB_FILTER") else service.hop_items
                hop = make_hop_augmenter(hop_lookup)
                logger.info("판정 전 재검색 루프를 켭니다 runId=%s 상한=%d (3홉 확장 + LLM)", args.run_id, retry.limit)
    backend_url = os.environ.get("AGENT_BACKEND_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    model_url = os.environ.get("AGENT_MODEL_BASE_URL")
    model_name = os.environ.get("AGENT_MODEL_NAME")
    # 추천 문구는 판정 모델과 다른 이름(같은 서버의 기본 모델 등)을 쓸 수 있다. 없으면 판정 모델과 같다
    suggest_model_name = os.environ.get("AGENT_SUGGEST_MODEL_NAME") or model_name
    model_key = os.environ.get("AGENT_MODEL_API_KEY", "")
    # 판정 모델 반복 출력 억제 (vLLM frequency_penalty). 비우면 보내지 않는다
    penalty = os.environ.get("AGENT_MODEL_FREQUENCY_PENALTY", "").strip()
    frequency_penalty = float(penalty) if penalty else None

    with httpx.Client(timeout=60) as client, httpx.Client(timeout=3) as events_client:
        def judge(job, search):
            if test_failure_run_id and job.run_id == test_failure_run_id:
                logger.info("테스트 전용 판정 실패 주입 runId=%s", job.run_id)
                raise ModelUnavailable
            if not model_url or not model_name:
                raise ModelUnavailable
            return judge_with_http(client, model_url, model_name, job, search, model_key,
                                   prompt_variant=args.prompt_variant, frequency_penalty=frequency_penalty)

        def suggest(job, avoid=()):
            # 판정과 같은 AGENT_MODEL_* 연결을 쓰되, 모델 이름은 AGENT_SUGGEST_MODEL_NAME, 프롬프트·출력 스키마는 추천 전용
            if not model_url or not suggest_model_name:
                raise ModelUnavailable
            return suggest_with_http(client, model_url, suggest_model_name, job, model_key, avoid)

        judge = timer.wrap("판정 모델 호출", judge, _judge_summary)
        suggest = timer.wrap("추천 문구 모델 호출", suggest)
        suggest_check = None
        if search is not None and queued_stage == "RA_SUGGEST":
            def suggest_check(job, text):
                # 추천 문구를 재심의(RA_RECHECK)와 같은 경로로 검색·판정한다. 첨부는 원문 것이라 넘기지 않는다.
                # 검색은 외부 LLM 호출이 없는 전략으로 한다 (check_search)
                probe = job.model_copy(update={"text": text, "stage": "RA_RECHECK", "attachments": []})
                with timer.step("추천 문구 최종 검증"):
                    return evaluate_with_search(probe, check_search, judge,
                                                **({"supplement": supplement} if supplement is not None else {}))

        guard = job_guard if job_guard is not None else _job_guard()
        def input_guard(job):
            with timer.step("입력 가드레일"):
                decision = (guard or JobGuard(mode="rules")).check(job)
            timer.annotate(decision.summary())
            return decision

        def send_events(run_id: str, events: list[dict]) -> None:
            # 진행 기록 전용 연결 (보내기 스레드에서 쓴다). 늦어도 심의를 붙잡지 않게 짧게 기다린다
            response = events_client.post(
                f"{backend_url}/internal/v1/review-runs/{quote(run_id, safe='')}/events",
                headers={"Authorization": f"Bearer {token}"}, json={"events": events},
            )
            response.raise_for_status()

        def progress(run_id: str) -> ProgressSink | None:
            if os.environ.get("AGENT_PROGRESS_EVENTS", "on").lower() == "off":
                return None
            return ProgressSink(run_id, send_events)

        def notify(run_id: str, payload: dict) -> None:
            response = client.post(
                f"{backend_url}/internal/v1/review-runs/{quote(run_id, safe='')}/completion",
                headers={"Authorization": f"Bearer {token}"}, json=payload, timeout=10,
            )
            response.raise_for_status()
            if response.status_code != 200:
                raise httpx.HTTPStatusError("Backend did not acknowledge the result.", request=response.request, response=response)

        def notify_summary(_, run_id: str, payload: dict) -> dict:
            # 최종 결과는 trace metadata(result.*)에도 올려 Langfuse 목록에서 상태·판정으로 걸러 볼 수 있게 한다
            summary = _completion_summary(payload)
            timer.annotate({f"result.{key}": value for key, value in summary.items() if value is not None})
            return summary

        try:
            # 실험 옵션을 켰을 때만 supplement를 넘긴다 (기본 호출은 이전과 같다)
            options = {"supplement": supplement} if supplement is not None else {}
            # 추천 문구 최종 검증기는 검색기를 준비했을 때만 있다. 없으면 run_one이 추천 문구를 보내지 않고 실패한다
            if suggest_check is not None:
                options |= {"suggest_check": suggest_check, "suggest_attempts": suggest_attempts,
                            "confirmed_facts": lambda job: confirmed_product_facts(job, check_search, strict=fv18_enabled())}
            # 챗봇 Agent 추천도 켰을 때만 (AGENT_CHATBOT_ADAPTER=on, 기본 off). 켜면 AGENT_SUGGEST_MODEL_NAME 대신 OpenAI를 쓴다
            if _on("AGENT_CHATBOT_ADAPTER"):
                options["chatbot_generator"] = timer.wrap(
                    "챗봇 추천 문구 모델 호출", openai_generator(os.environ.get("AGENT_CHATBOT_MODEL") or CHATBOT_MODEL))
            # 그래프 전환도 켰을 때만 넘긴다 (AGENT_REVIEW_GRAPH=on, 기본 off)
            if _on("AGENT_REVIEW_GRAPH"):
                logger.info("검색 심의를 LangGraph 그래프로 처리합니다 runId=%s", args.run_id)
                options["use_graph"] = True
                options["active_index_version"] = active_index_version
                if planner is not None:  # 계획 단계 (AGENT_REVIEW_PLAN=on, 기본 off)
                    options["planner"] = planner
                    options["search_with"] = search_with
                    if retry is not None:  # 재검색 루프 (AGENT_REVIEW_RETRY=on, 기본 off)
                        options["retry"] = retry
                        options["hop"] = hop
            # 백엔드 시간 제한에 맞추기도 설정했을 때만 (AGENT_RUN_TIMEOUT_SECONDS, 백엔드 180초보다 조금 짧게)
            if (timeout := _run_timeout(parser)) is not None:
                options["run_timeout"] = timeout
            with contextlib.ExitStack() as stack:
                # 체크포인터는 그래프로 검색 심의할 때만 연다 (AGENT_CHECKPOINT=on). 열지 못해도 심의는 그대로 한다
                if options.get("use_graph") and search is not None and _on("AGENT_CHECKPOINT"):
                    try:
                        from .checkpoints import open_checkpointer
                        with timer.step("체크포인터 연결"):
                            options["checkpointer"] = checkpointer() if checkpointer else stack.enter_context(
                                open_checkpointer(os.environ["AGENT_DATABASE_URL"]))
                    except Exception as exc:  # noqa: BLE001 - 의존성 없음·DB 권한 부족 등
                        logger.warning("체크포인터 없이 심의합니다 runId=%s error=%s",
                                       args.run_id, type(exc).__name__)
                with timer.step("심의 실행"):
                    sent = run_one(store, args.run_id, args.snapshot, judge, timer.wrap("완료 통지 전송", notify, notify_summary), search,
                                   suggest=suggest, progress=progress, input_guard=input_guard, **options)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            status = f" HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else ""
            print(f"완료 통지 전송에 실패했습니다.{status} 저장한 결과는 같은 runId로 다시 전송할 수 있습니다.")
            return 1

    if supplement is not None:
        logger.info("보완 검색 기록 runId=%s %s", args.run_id, supplement.traces)
    if sent == EXPIRED:
        print("시간 제한이 지나 결과를 보내지 않고 끝냈습니다(백엔드가 시간 초과로 처리).")
    else:
        print("완료 통지를 전송했습니다." if sent else "처리할 심의 작업이나 보류 중인 완료 통지가 없습니다.")
    return 0 if sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
