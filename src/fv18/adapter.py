"""추천 최종 검사 연동 어댑터 (연구용). 계약은 운영(main)의 final_check_rules 그대로다:
    (작업, 문구, 확인된 제품 사실) → 걸린 규칙 이름 튜플. 빈 튜플이면 통과.

근거는 셋을 따로 받는다: 공식 기준(기준표·원료 목록, C가 직접 읽음), 확인된 제품 사실(product_facts, 건강기능식품만),
미검증 사용자 진술(job.additional_product_info). 문구는 바꾸지 않으므로 법령 판정에는 원문이 간다.

  - 기존 검사의 다른 규칙(질병·단정·증빙·기능성 등)은 그대로 돌려준다
  - NEW_NUMBER는 C가 통과시키고 문구의 모든 수치가 대상·단위·기준·조건까지 검증됐을 때만 푼다
  - NEW_FACT는 C가 통과시키고 그 표현이 접수 정보의 부재 주장과 맞을 때만, UNGROUNDED_TERM은 C가 통과시킬 때만 푼다
  - C만 보류한 이유가 '사용자 진술에만 있는 원료'뿐이면 기존 판단을 따른다 (진술은 확인 사실로 올리지 않는다)
  - 그 밖에 C가 막으면 기존 규칙을 그대로, 기존 검사가 통과였으면 main에 있는 규칙 이름을 붙인다
  - C에서 예외가 나면 풀지 않는다
"""
import importlib
import logging
import re
import sys
import uuid
from pathlib import Path

RESEARCH = Path(__file__).resolve().parent / "research"
if str(RESEARCH) not in sys.path:
    sys.path.append(str(RESEARCH))          # 뒤에 붙인다. 운영 모듈을 가리지 않는다

import claims  # noqa: E402
import engine  # noqa: E402
from fvsrc.retrieval.product_fact_lookup import same_ingredient  # noqa: E402

RELAXABLE = {"UNGROUNDED_TERM", "NEW_FACT", "NEW_NUMBER"}
logger = logging.getLogger("fv17.adapter")


def confirmed_for(job, product_facts) -> list:
    """검색으로 확인한 사실. 원료명이 붙은 사실은 접수 주원료와 같을 때만 쓴다 (사용자가 추천 중에 적은 주원료로는 확인하지 않는다)."""
    if job.product_category != "HEALTH_FUNCTIONAL_FOOD":
        return []
    registered = [v for v in job.main_ingredients or [] if v and v.strip()]
    out = []
    for f in product_facts:
        names = [c.removeprefix("원료명 ") for c in f.get("conditions") or [] if c.startswith("원료명 ")]
        if not names or any(same_ingredient(n, i) for n in names for i in registered):
            out.append({"factText": f["factText"], "conditions": list(f.get("conditions") or [])})
    return out


def product_of(job, product_facts, skipped) -> dict:
    return {"title": job.title, "ingredients": list(job.main_ingredients), "info": dict(job.additional_product_info or {}),
            "category": job.product_category, "recognitionNo": job.recognition_no, "skipped": list(skipped),
            "confirmed": confirmed_for(job, product_facts)}


def combine(base: tuple, text: str, product: dict, decide=engine.decide) -> tuple:
    if set(base) - RELAXABLE:
        return base
    uid = "a" + uuid.uuid4().hex[:8]
    with claims.memo():
        decision = decide(uid, text, product)
        if decision == "통과":
            # 막았던 규칙은 그것이 가리킨 내용을 확인했을 때만 푼다
            if "NEW_NUMBER" in base and not claims.numbers_verified(uid, text, product):
                return base
            if "NEW_FACT" in base and not claims.facts_verified(uid, text, product):
                return base
            return ()
        if engine.statement_only(uid, text, product):
            return base
        if base:
            return base
        number = decision == "정보 부족" and claims.state(uid, text, product)["v"]["quantities"]
        return ("NEW_NUMBER",) if number else ("UNVERIFIED",)


def needs_evidence(sc, text: str, facts: list) -> tuple:
    """원산지·제조·무첨가 표현은 접수자 진술만으로 내보내지 않는다 (PM 정책: 고위험 주장은 근거 확인)."""
    known = re.sub(r"\s+", "", " ".join(f["factText"] + " " + " ".join(f["conditions"]) for f in facts))
    out = []
    for pattern, needed in ((sc.ORIGIN_RE, "ORIGIN_MANUFACTURING"), (sc.FACT_RE, "PRODUCT_FEATURE")):
        if any(re.sub(r"\s+", "", m.group()) not in known for m in pattern.finditer(text)):
            out.append({"code": "NEW_FACT", "neededInfo": needed, "conflict": False})
    return tuple(out)


def warm_up(sc, decide) -> None:
    """형태소 분석 모델과 자료 읽기(약 3초)를 첫 요청이 아니라 워커가 시작할 때 한다."""
    product = {"title": "배즙", "ingredients": ["배"], "info": {"PRODUCT_FEATURE": "1포 80ml"}, "category": "GENERAL_FOOD",
               "recognitionNo": None, "skipped": [], "confirmed": []}
    try:
        combine((), "1포 80ml 배즙", product, decide)
    except Exception as exc:  # noqa: BLE001 - 준비 실패는 요청 처리에서 다시 드러난다
        logger.warning("사실 검증 준비 실패 error_type=%s", type(exc).__name__)


def make(suggestion, skipped_info=None, decide=engine.decide):
    """suggestion: 운영(main) 또는 CP49.1의 src.supervisor.suggestion 모듈. 돌려주는 함수가 final_check_rules를 대신한다."""
    original = suggestion.final_check_rules
    skipped_of = skipped_info or getattr(suggestion, "skipped_info", lambda job: ())

    sc = importlib.import_module("src.guardrail.suggestion_check")

    def checked_rules(job, text, product_facts=()):
        base = original(job, text, product_facts)
        try:
            product = product_of(job, product_facts, skipped_of(job))
            return combine(tuple(base), text, product, decide) or needs_evidence(sc, text, product["confirmed"])
        except Exception as exc:  # noqa: BLE001 - 확인하지 못하면 풀지 않는다
            logger.warning("주장별 검증 실패 error_type=%s", type(exc).__name__)
            return tuple(base) or ("UNVERIFIED",)

    checked_rules.original = original
    warm_up(sc, decide)
    return checked_rules
