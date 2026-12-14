"""판정 가드레일(evaluate_search)이 막는 것과 지금 막지 못하는 것.

응답 형식·코드·근거 조합의 기본 경우는 test_eval_judge_vllm.py의 CASES가 확인한다. 여기서는 거기에 없는
진짜와 가짜가 섞인 근거, 시행 전 조항, 검색 실패를 본다.
NO_EVIDENCE 처리 방식은 팀에서 정하는 중이라 여기서 다루지 않는다.
test_known_limit_*은 바람직한 동작이 아니라 현재 동작을 기록한다. 가드레일을 보강하면 기대값을 함께 바꾼다.
"""

from datetime import date

import pytest

from src.supervisor.fixed_review import FAILURES, Prediction, evaluate_search
from src.supervisor.retrieval_evidence import search_from_retrieval
from src.supervisor.review_jobs import ReviewJob

A, B, FUTURE, CASE, FACT = "d:B001:R003", "d:B001:R012", "d:B001:R004", "c:R1", "f:R1"
CODES = {A: ["1-가"], B: ["3"], FUTURE: ["1-나"]}


def job(**o):
    return ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": "r", "reviewId": "v", "stage": "AI_SCREENING", "title": "t",
        "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "mainIngredients": [], "text": "감기를 예방하고 면역력을 높이는 차", "attachments": [], **o})


def item(cid, kind="LEGAL_PROVISION", citation="별표 1", temporal="IN_FORCE", **o):
    return {"evidenceType": kind, "documentId": cid.split(":")[0], "chunkId": cid, "documentTitle": "가상 기준", "citation": citation,
            "quote": "원문", "source": {"url": None, "path": "x", "page": None, "span": None}, "temporalStatus": temporal, "conditions": [], **o}


def search(items, status="FOUND", **targets):
    kinds = {i["evidenceType"] for i in items}
    t = {"LEGAL_PROVISION": "NO_MATCH", "REFERENCE_CASE": "NO_MATCH", **{k: "FOUND" for k in kinds}, **targets}
    return search_from_retrieval({"schemaVersion": "1.0", "status": status, "asOfDate": date(2026, 12, 14).isoformat(),
        "targetStatuses": {k: {"status": v, "count": sum(i["evidenceType"] == k for i in items)} for k, v in t.items()}, "results": items}, job(), CODES)


# 시행 중 조항 2개, 시행 전 조항 1개, 사례 1개, 상품 사실 1개
FULL = [item(A), item(B), item(FUTURE, temporal="SCHEDULED"), item(CASE, "REFERENCE_CASE", None), item(FACT, "PRODUCT_FACT", "2023-1", applicability="CONFIRMED")]


def run(items=FULL, status="FOUND", targets=None, **p):
    """(SUCCEEDED 또는 오류 코드, 모델을 불렀는지, 완료 통지)."""
    called = []

    def model(_, __):
        called.append(1)
        return Prediction(**{"sentenceId": "s1", "decision": "UNSUITABLE", "violationCode": "1-가", "rationale": "이유", "evidenceIds": ["law:" + A], "caseIds": [], **p})
    out = evaluate_search(job(), search(items, status, **(targets or {})), model)
    return out["runStatus"] if out["runStatus"] == "SUCCEEDED" else out["error"]["code"], bool(called), out


@pytest.mark.parametrize("p", [
    pytest.param({"evidenceIds": ["law:" + A, "law:없는근거"]}, id="진짜+가짜 법령"),
    pytest.param({"caseIds": ["case:없는사례"]}, id="가짜 판례"),
    pytest.param({"caseIds": ["case:" + CASE, "case:없는사례"]}, id="진짜+가짜 판례"),
    pytest.param({"evidenceIds": ["fact:" + FACT]}, id="상품 사실을 법령으로 인용"),
    pytest.param({"evidenceIds": ["law:" + FUTURE], "violationCode": "1-나"}, id="시행 전 조항으로 부적합"),
    pytest.param({"evidenceIds": ["law:" + B]}, id="다른 조항의 코드"),
    pytest.param({"violationCode": "1-가, 3", "evidenceIds": ["law:" + A, "law:" + B]}, id="코드 두 개를 한 칸에"),
    pytest.param({"decision": "SUITABLE", "violationCode": None, "evidenceIds": ["law:없는근거"]}, id="적합인데 가짜 법령"),
])
def test_bad_citation_or_code_is_rejected(p):
    assert run(**p)[0] == "INVALID_MODEL_OUTPUT"


@pytest.mark.parametrize(("items", "status", "targets", "want"), [
    pytest.param([item(A), item(A)], "FOUND", {}, "SEARCH_FAILED", id="같은 근거 ID 중복"),
    pytest.param([item(A)], "PARTIAL", {"LEGAL_PROVISION": "FAILED"}, "SEARCH_FAILED", id="법령 검색 실패"),
])
def test_stops_before_calling_the_model(items, status, targets, want):
    code, called, out = run(items, status=status, targets=targets)
    assert (code, called) == (want, False)
    assert out["error"]["message"] == FAILURES[want][0] and "report" not in out


def test_judges_with_laws_when_only_case_search_failed():
    assert run([item(A)], status="PARTIAL", targets={"REFERENCE_CASE": "FAILED"})[:2] == ("SUCCEEDED", True)


# ---------- 지금 막지 못하는 것 ----------
@pytest.mark.parametrize("p", [
    pytest.param({"rationale": "식품위생법 제999조에 따라 위반이다"}, id="이유에 없는 법 조항"),
    pytest.param({"rationale": "위반 사항이 없어 적합하다"}, id="판정과 반대되는 이유"),
    pytest.param({"evidenceIds": ["law:" + A, "law:" + FUTURE]}, id="두 번째 근거가 시행 전 조항"),
    pytest.param({"violationCode": "3", "evidenceIds": ["law:" + B]}, id="문구와 덜 맞는 조항 선택"),
])
def test_known_limit_accepted(p):
    assert run(**p)[0] == "SUCCEEDED"


def test_known_limit_only_one_violation_code_is_reported():
    _, _, out = run(evidenceIds=["law:" + A, "law:" + B])
    f = out["report"]["findings"]
    assert len(f) == 1 and f[0]["violationCode"] == "1-가" and len(f[0]["sources"]) == 2
    assert not any("additional" in k.lower() for k in f[0])
