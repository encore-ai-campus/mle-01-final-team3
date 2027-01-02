"""CoT·ReAct 실험 옵션 (기본 운영 동작에는 쓰이지 않는다).

- 판정 프롬프트 변형: baseline(기본, 운영 그대로)과 cot(실험 계약의 단계별 근거 검토 지시를 시스템 프롬프트 뒤에 붙임),
  grouped(근거를 위반 코드별로 묶은 요약 codeCandidates·broadOnly를 덧붙임, evidence_grouping 참고),
  linked(grouped + 코드마다 예외·인용 조항 고리)
- R3b 근거 부족 판단과 최대 1회 보완 검색(annex_item_search): 최초 검색 응답의 필드만 읽는다. 정답 라벨은 입력에 없다
  (이 모듈의 함수는 ReviewJob·검색 응답·검색 함수만 받는다)
- 보완 검색이 실패해도 최초 근거로 판정을 계속한다. R3b는 최초 법령 근거가 이미 있을 때만 발동하므로(호 머리행이 있어야 함)
  NO_EVIDENCE·SEARCH_FAILED 판단은 병합 후에도 기존 evaluate_search가 그대로 맡는다
- 표본별 발동 이유·호출 횟수·결과·소요 시간은 R3bSupplement.traces에 남긴다

R3b 규칙은 scripts/cp07_evidence_gap_rules.py의 R3b와 같다 (tests/test_agent_experiment_options.py가 고정 스냅샷 64건에서 같은 결과를 확인한다).
"""
import copy
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from fvsrc.retrieval.search_snapshot import annex_item_search, response_json
from fvsrc.supervisor.evidence_grouping import (GROUPED_HEADER, GROUPED_INSTRUCTION, LINKED_INSTRUCTION, ChunkMeta,
                                              corpus_chunk_meta, group_by_code)

logger = logging.getLogger(__name__)

PROMPT_VARIANTS = ("baseline", "cot", "grouped", "linked", "facts_c")
# facts_c: CP31에서 정한 프롬프트 C. 확인된 상품 사실이 있는 건강기능식품에만 덧붙이고 나머지는 운영 프롬프트 그대로다.
# 평가(CP31·CP32)에서 쓴 글자와 똑같아야 한다. 바꾸면 다시 평가한다 (tests/test_model_http.py가 지문을 확인한다)
FACTS_C_INSTRUCTION = (
    "\n"
    "\n"
    "[인정 기능성 비교: 제품 정보가 확인된 건강기능식품에만 적용]\n"
    "광고의 개별 주장을 인정 기능성과 대조하고, 실제 표현 및 제공된 법령의 요건에 맞는 주 위반 코드를 고르세요.\n"
    "- 인정된 효과와 적용 대상·원인·전제 조건·효과 범위·확실성의 의미가 모두 유지되는 표현은 단순한 표현 차이로 위반 처리하지 않습니다. 조건 삭제·변경으로 기존 인정 효과를 오인하게 하는 경우에는 5-아의 요건을 검토합니다.\n"
    "- 인정된 효과와 별개인 기능을 새로 주장하는 경우에는 4-나의 요건을 검토합니다. 별도의 효과 추가를 단지 기존 효과의 범위 변경이라는 이유로 5-아로 분류하지 않습니다.\n"
    "- 질병 치료 등 법령상 기능성으로 인정될 수 없는 사항을 실제로 인정받은 것처럼 명시하거나 암시하는 주장이 있으면 5-자의 요건도 별도로 검토합니다. 해당 요건이 충족되고 광고의 직접적인 허위 인정 주장에 대응하는 인용 가능한 근거가 있으면 주 코드로 고려합니다. 단순히 인정정보와 다르거나 질병을 언급했다는 이유로 5-자를 적용하지 않습니다.\n"
    "- 질병 예방·치료·관련성 등은 각각 해당 법령의 요건과 예외를 확인합니다. 실제로 인정된 기능성 또는 명확히 분리된 질병정보 등 예외를 놓치지 마세요. 여러 코드가 적용 가능하면 실제 위반 표현에 직접 대응하는 가장 구체적인 근거를 선택하고 이유를 설명하세요.\n"
    "- 위 지침은 법령 적용 요건을 대체하지 않습니다. 검색 후보의 존재만으로 위반을 확정하거나 확인되지 않은 사실을 추정하지 마세요. 다른 광고 위반 유형도 기존 기준에 따라 확인하세요. 기존 응답 JSON 필드만 출력하세요.\n"
)
SUPPLEMENT_MODES = ("off", "r3b")
COT_HEADER = "\n\n[단계별 근거 검토 지시]\n"
COT_INSTRUCTION = (
    "다음 순서로 근거를 검토한 뒤 최종 JSON만 출력하세요. "
    "(1) 광고 문구의 주장을 확인하고, (2) 각 법령 인용의 적용 조건·기준일·allowedCodes를 대조하며, "
    "(3) 예외나 반대 근거를 확인하고, (4) 가장 적절한 대표 코드와 근거를 선택하세요. "
    "중간 추론은 JSON 밖에 쓰지 말고 rationale에는 결론에 필요한 근거 요지만 간결하게 적으세요."
)


def apply_prompt_variant(messages: list[dict], variant: str, chunk_meta: ChunkMeta | None = None) -> list[dict]:
    """baseline은 messages를 그대로 돌려준다. 나머지는 복사본을 바꾼다.

    cot: 시스템 프롬프트 뒤에 단계별 검토 지시를 붙인다.
    grouped: 사용자 JSON의 evidence는 그대로 두고 codeCandidates·broadOnly를 덧붙이며, 시스템 프롬프트 뒤에 읽는 법을 붙인다.
    linked: grouped에 코드마다 예외·인용 고리를 더한다. chunk_meta가 없으면 고정 말뭉치에서 읽는다.
    facts_c: 확인된 상품 사실이 있는 건강기능식품이면 인정 기능성 비교 지시를 붙인다. 아니면 그대로다.
    evidence가 그대로라 응답 스키마(narrow_schema)는 baseline과 같다.
    """
    if variant == "baseline":
        return messages
    if variant not in PROMPT_VARIANTS:
        raise ValueError(f"알 수 없는 프롬프트 변형: {variant}")
    changed = copy.deepcopy(messages)
    if variant == "cot":
        changed[0]["content"] += COT_HEADER + COT_INSTRUCTION
        return changed
    request = json.loads(changed[-1]["content"])
    if variant == "facts_c":
        if request["productCategory"] == "HEALTH_FUNCTIONAL_FOOD" and request["productFacts"]:
            changed[0]["content"] += FACTS_C_INSTRUCTION
        return changed
    linked = variant == "linked"
    request.update(group_by_code(request.get("evidence") or [],
                                 (chunk_meta or corpus_chunk_meta) if linked else None))
    changed[-1]["content"] = json.dumps(request, ensure_ascii=False)
    changed[0]["content"] += GROUPED_HEADER + (LINKED_INSTRUCTION if linked else GROUPED_INSTRUCTION)
    return changed


def _ho(code: str) -> str:
    return code.split("-")[0]


def r3b_gap(fixed_results: list[dict]) -> dict:
    """R3b: 호 머리행(허용 코드 2개 이상)이 있는데 같은 호의 목 단위 행(허용 코드 1개)이 없다.

    fixed_results는 search_from_retrieval(...).model_dump(mode="json")["results"]다. 검색 응답의 필드만 쓴다.
    """
    legal = [f for f in fixed_results if f["evidence_type"] == "LEGAL_PROVISION"]
    judg = [f for f in legal if f["allowed_codes"]]
    item_hos = {_ho(f["allowed_codes"][0]) for f in judg if len(f["allowed_codes"]) == 1}
    head_only = sorted({_ho(c) for f in judg if len(f["allowed_codes"]) > 1 for c in f["allowed_codes"]} - item_hos)
    head_ids = [f["chunk_id"] for f in judg
                if len(f["allowed_codes"]) > 1 and _ho(f["allowed_codes"][0]) in head_only]
    return {"fire": bool(head_only), "headOnlyHo": head_only, "headChunkIds": head_ids}


class R3bSupplement:
    """최초 검색 응답에서 R3b를 판단하고, 발동하면 구조 조회를 최대 1회 호출해 병합한다.

    lookup은 EvidenceSearchService.annex_items(request, head_chunk_ids) 또는 같은 서명의 재생 함수다.
    __call__은 병합 응답(발동하지 않았거나 보완이 실패하면 최초 응답 그대로)을 돌려준다. 보완 검색 예외는 올리지 않는다.
    """

    def __init__(self, lookup: Callable[[dict, list[str]], Any], clock: Callable[[], float] = time.perf_counter):
        self.lookup = lookup
        self.clock = clock
        self.traces: list[dict] = []

    def __call__(self, job, request: dict, payload: dict) -> dict:
        from fvsrc.supervisor.retrieval_evidence import search_from_retrieval  # 순환 import 방지

        trace = {"runId": job.run_id, "outcome": "NOT_TRIGGERED", "fired": False, "headChunkIds": [],
                 "calls": 0, "status": None, "newUniqueLegalResultCount": 0, "stillTriggered": None,
                 "seconds": 0.0, "error": None}
        self.traces.append(trace)
        if payload.get("status") == "FAILED":
            trace["outcome"] = "SKIPPED_INITIAL_FAILED"
            return payload
        gap = r3b_gap(search_from_retrieval(payload, job).model_dump(mode="json")["results"])
        trace["fired"], trace["headChunkIds"] = gap["fire"], gap["headChunkIds"]
        if not gap["fire"]:
            return payload
        started = self.clock()
        trace["calls"] = 1  # 최대 1회: 이 객체는 표본당 한 번만 호출되고, 보완 요청은 다시 보완할 수 없다(:retry1)
        try:
            _, retry, merged = annex_item_search(self.lookup, request, payload, gap["headChunkIds"])
        except Exception as exc:  # noqa: BLE001 - 보완 실패는 최초 근거로 계속 판정한다
            trace.update(outcome="LOOKUP_FAILED", error=type(exc).__name__)
            trace["seconds"] = round(self.clock() - started, 4)
            logger.warning("보완 검색 실패 runId=%s 최초 근거로 계속합니다: %s", job.run_id, trace["error"])
            return payload
        trace["seconds"] = round(self.clock() - started, 4)
        retry_status = response_json(retry).get("status")
        trace["status"] = retry_status
        initial_keys = {(r["evidenceType"], r["chunkId"]) for r in payload["results"]}
        trace["newUniqueLegalResultCount"] = sum(
            (r["evidenceType"], r["chunkId"]) not in initial_keys for r in merged["results"])
        trace["stillTriggered"] = r3b_gap(search_from_retrieval(merged, job).model_dump(mode="json")["results"])["fire"]
        trace["outcome"] = "RETRY_FAILED_CONTINUED" if retry_status == "FAILED" else "SUPPLEMENTED"
        return merged
