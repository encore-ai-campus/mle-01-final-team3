"""검색기 응답(벡터 검색 설계서 v0.2 §11) → Agent 판정 입력 변환과 위반 코드 후보 규칙."""

import json
import runpy
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.supervisor.build_annex1_code_map import annex1_rows, notice_annex1_rows
from src.supervisor.fixed_review import FAILURES, Prediction, evaluate_search, model_messages
from src.supervisor.retrieval_evidence import evaluate_with_search, retrieval_request, search_from_retrieval
from src.supervisor.review_jobs import ReviewJob
from src.supervisor.violation_codes import VIOLATION_CODES, allowed_codes

ROOT = Path(__file__).resolve().parents[1]
ACT = "식품 등의 표시ㆍ광고에 관한 법률"
DECREE = "식품 등의 표시ㆍ광고에 관한 법률 시행령"
LAW_CHUNK = "7d237411cc7cb62e:A008:P001:I003"


def make_job(**overrides) -> ReviewJob:
    data = {
        "schemaVersion": "1.0", "runId": "run_ret_001", "reviewId": "revw_001", "stage": "AI_SCREENING",
        "title": "천연벌꿀 인터넷 광고", "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE",
        "mainIngredients": [], "text": "면역력 강화, 피로회복", "attachments": [],
    }
    return ReviewJob.model_validate({**data, **overrides})


def test_recognition_number_is_sent_as_product_fact_target():
    job = make_job(productCategory="HEALTH_FUNCTIONAL_FOOD", recognitionNo="제2023-040호")
    request = retrieval_request(job, date(2026, 12, 1))
    assert request["product"]["identifiers"] == {"recognitionNo": "제2023-040호"}
    assert request["searchTargets"] == ["LEGAL_PROVISION", "REFERENCE_CASE", "PRODUCT_FACT"]


def test_confirmed_product_fact_enters_judge_context_with_stable_id():
    job = make_job(productCategory="HEALTH_FUNCTIONAL_FOOD", recognitionNo="2023-40")
    fact = result("3422fc7d2d8aad23:R000001", evidence_type="PRODUCT_FACT",
                  title="개별인정형 정보", citation="2023-40", quote="관절 건강에 도움을 줄 수 있음")
    fact["applicability"] = "CONFIRMED"
    fact["supportingSources"] = [{"documentId": "389128677e1eb090", "chunkId": "389128677e1eb090:R000002",
                                  "source": {"url": None, "path": "source.json", "page": None, "span": "record 2"}}]
    found = search_from_retrieval(response([fact], targets={"PRODUCT_FACT": "FOUND"}), job, {})
    assert found.product_facts == ["관절 건강에 도움을 줄 수 있음"]
    assert found.results[0].result_id == "fact:3422fc7d2d8aad23:R000001"
    assert found.results[0].supporting_sources[0].chunk_id == "389128677e1eb090:R000002"


def test_unverified_product_fact_is_not_used_as_product_fact():
    job = make_job(productCategory="HEALTH_FUNCTIONAL_FOOD", recognitionNo="2023-40")
    fact = result("3422fc7d2d8aad23:R000001", evidence_type="PRODUCT_FACT", quote="관절 건강")
    found = search_from_retrieval(response([fact], targets={"PRODUCT_FACT": "FOUND"}), job, {})
    assert found.product_facts == [] and found.results == []


def result(chunk_id, evidence_type="LEGAL_PROVISION", title=ACT, citation="제8조 제1항 제3호",
           quote="3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고", temporal="IN_FORCE"):
    return {
        "evidenceId": None, "evidenceType": evidence_type, "documentId": chunk_id.split(":")[0], "chunkId": chunk_id,
        "documentTitle": title, "documentVersion": None, "citation": citation, "quote": quote,
        "quoteStartOffset": 0, "quoteEndOffset": len(quote),
        "source": {"url": None, "path": "data/data_parsing/law/x.json", "page": None, "span": citation},
        "effectiveFrom": "2025-09-19", "effectiveTo": None, "temporalStatus": temporal,
        "applicability": "UNVERIFIED", "conditions": [], "score": {"retrieval": 0.03, "rerank": None},
    }


def response(results, status="FOUND", targets=None):
    targets = targets or {"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "FOUND"}
    return {
        "schemaVersion": "1.0", "requestId": "req_001", "sentenceId": "s1", "status": status,
        "asOfDate": "2026-12-01", "datePolicy": "IN_FORCE", "indexVersion": "bm25-test+dense-test",
        "targetStatuses": {t: {"status": s, "count": sum(r["evidenceType"] == t for r in results), "failure": None}
                           for t, s in targets.items()},
        "results": results, "failure": None,
    }


def test_agent_code_list_matches_backend():
    backend = runpy.run_path(str(ROOT / "src/backend/app/reviews/codes.py"))["VIOLATION_CODES"]
    assert set(VIOLATION_CODES) == backend and len(VIOLATION_CODES) == len(backend)


@pytest.mark.parametrize(("title", "citation", "codes"), [
    (ACT, "제8조 제1항 제3호", ["3"]),
    ("식품 등의 표시·광고에 관한 법률(현행)", "제8조제1항제1호", ["1-가", "1-나", "1-다", "1-라"]),
    (ACT, "제8조 제1항 제9호", ["법8-1-9"]),
    (ACT, "제8조 제1항", []),                                # 각 호를 특정하지 않은 항 전체
    (DECREE, "제8조 제1항 제3호", []),                        # 시행령은 별표 1 표로만
    ("표시ㆍ광고의 공정화에 관한 법률", "제8조 제1항 제2호", []),  # 다른 법률
    ("식품등의 부당한 표시 또는 광고의 내용 기준", "page 2, lines 1-23", []),
])
def test_codes_from_act_citation(title, citation, codes):
    assert allowed_codes(title, citation, "x:1", {}) == codes


def test_annex1_rows_follow_item_and_subitem_order():
    texts = [
        ("B001", "부당한 표시 또는 광고의 내용(제3조제1항 관련) 1. 질병의 예방…", "parent"),
        ("B001:R002", "1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 다음 각 목의 표시 또는 광고", None),
        ("B001:R003", "가. 질병 또는 질병군의 발생을 예방한다는 내용의 표시ㆍ광고", None),
        ("B001:R004", "나. 질병 또는 질병군에 치료 효능이 있다는 내용의 표시ㆍ광고", None),
        ("B001:R005", "효능이 있다는 내용으로 이어지는 행", None),
        ("B001:R012", "3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고. 다만, 다음 각 목", None),
        ("B001:R013", "가. 특수영양식품 등 예외", None),
        ("B001:R039", "8. 사행심을 조장하거나 음란한 표현을 사용하여 … 다음 각 목의 표시 또는 광고", None),
        ("B001:R040", "가. 판매 사례품이나 경품의 제공 등 사행심을 조장하는 내용의 표시ㆍ광고", None),
        ("B001:R042", "비고 제1호 및 제3호에도 불구하고 다음 각 호에 해당하는 표시ㆍ광고는 부당한 표시 또는 광고행위로 보지 않는다.", None),
        ("B001:R043", "1. 「식품위생법 시행령」 제21조제8호의 식품접객업 영업소에서 … 표시ㆍ광고", None),
    ]
    chunks = [{"chunk_id": f"426e:{cid}", "text": text, "table_role": role} for cid, text, role in texts]
    assert [row["codes"] for row in annex1_rows(chunks)] == [
        [], ["1-가", "1-나", "1-다", "1-라"], ["1-가"], ["1-나"], ["1-나"],
        ["3"], [],      # 제3호 단서의 예외 목
        ["8"], ["8"],   # 목 코드가 없는 호는 호 코드
        [], [],         # 비고부터는 예외
    ]


def test_notice_annex1_herbal_names_map_to_2ga_only_when_titled_so():
    herbal = [{"chunk_id": "n:B001", "text": "한약의 처방명 및 이와 유사 명칭 [별표 1] …"}, {"chunk_id": "n:B001:R002", "text": "│갈근탕 │…"}]
    assert [row["codes"] for row in notice_annex1_rows(herbal)] == [["2-가"], ["2-가"]]
    other = [{"chunk_id": "n:B001", "text": "다른 기준 [별표 1]"}]
    assert [row["codes"] for row in notice_annex1_rows(other)] == [[]]


def test_retrieval_response_becomes_model_input_with_codes():
    retrieved = response([
        result(LAW_CHUNK),
        result("7d237411cc7cb62e:A008:P001:I001", citation="제8조 제1항 제1호", temporal="SCHEDULED"),
        result("426e:B001:R003", title=DECREE, citation="별표 1 / 원본 줄 7-8", quote="가. 질병 예방 표시ㆍ광고"),
        result("e25157ee2a78cbf1:R005006", "REFERENCE_CASE", "식품안전나라 식품관련법 위반사례", None, "면역력 강화, 피로회복"),
    ])
    search = search_from_retrieval(retrieved, make_job(), annex1_codes={"426e:B001:R003": ["1-가"]})

    assert search.target_statuses == {"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "FOUND"}
    assert [(item.result_id, item.allowed_codes) for item in search.results] == [
        (f"law:{LAW_CHUNK}", ["3"]),
        ("law:7d237411cc7cb62e:A008:P001:I001", []),  # 시행 전 근거에는 코드를 붙이지 않는다
        ("law:426e:B001:R003", ["1-가"]),
        ("case:e25157ee2a78cbf1:R005006", []),
    ]
    model_input = json.loads(model_messages("면역력 강화, 피로회복", "GENERAL_FOOD", search)[-1]["content"])
    assert model_input["asOfDate"] == "2026-12-01"
    assert model_input["evidence"][0] == {
        "id": f"law:{LAW_CHUNK}", "kind": "LAW", "reference": "제8조 제1항 제3호",
        "excerpt": retrieved["results"][0]["quote"], "conditions": [], "allowedCodes": ["3"],
    }


def test_retrieved_evidence_reaches_report():
    search = search_from_retrieval(response([result(LAW_CHUNK)], targets={"LEGAL_PROVISION": "FOUND"}), make_job(), {})

    def judge(job, evidence):
        return Prediction(sentenceId="s1", decision="UNSUITABLE", violationCode="3", rationale="기능성 표현",
                          evidenceIds=[f"law:{LAW_CHUNK}"], caseIds=[])

    completion = evaluate_search(make_job(), search, judge)
    assert completion["runStatus"] == "SUCCEEDED", completion
    source = completion["report"]["findings"][0]["sources"][0]
    assert (source["chunkId"], source["evidenceId"], source["reference"]) == (LAW_CHUNK, f"law:{LAW_CHUNK}", "제8조 제1항 제3호")


@pytest.mark.parametrize("state", ["SCHEDULED", "EXPIRED"])
def test_inactive_law_cannot_reach_judge(state):
    job = make_job()
    search = search_from_retrieval(response([result(LAW_CHUNK, temporal=state)]), job, {})
    assert search.results[0].temporal_status == state
    assert evaluate_search(job, search, unused_judge)["error"]["code"] == "NO_EVIDENCE"


@pytest.mark.parametrize("cite_unknown", [True, False])
def test_only_cited_unknown_law_is_flagged_and_annex_codes_are_retained(cite_unknown):
    job = make_job()
    annex, case = "426e:B001:R003", "case-doc:R005006"
    search = search_from_retrieval(response([
        result(LAW_CHUNK),
        result(annex, title=DECREE, citation="별표 1 / 원본 줄 7-8", temporal="UNKNOWN"),
        result(case, "REFERENCE_CASE", citation=None, temporal="UNKNOWN"),
        result("future:A008", temporal="SCHEDULED"),
        result("expired:A008", temporal="EXPIRED"),
    ]), job, {annex: ["1-가"]})

    def judge(job, evidence):
        assert [(item.chunk_id, item.temporal_status) for item in evidence.results] == [
            (LAW_CHUNK, "IN_FORCE"), (annex, "UNKNOWN"), (case, "UNKNOWN"),
        ]
        assert evidence.results[1].allowed_codes == ["1-가"]
        return Prediction(sentenceId="s1", decision="UNSUITABLE", violationCode="1-가" if cite_unknown else "3",
                          rationale="기능성 표현", evidenceIds=[f"law:{annex if cite_unknown else LAW_CHUNK}"],
                          caseIds=[f"case:{case}"])

    completion = evaluate_search(job, search, judge)
    assert completion["runStatus"] == "SUCCEEDED"
    assert completion["report"]["decision"] == "UNSUITABLE"
    flags = completion["report"].get("legalCheckFlags", [])
    assert [(flag["rule"], flag["evidenceIds"]) for flag in flags] == (
        [("LAW_VALIDITY_UNKNOWN", [f"law:{annex}"])] if cite_unknown else []
    )


@pytest.mark.parametrize(("decision", "chosen", "expected"), [
    ("UNSUITABLE", [], ["c1:R001", "c2:R002"]),  # 모델이 사례를 안 고르면 검색 순위대로 2건
    ("UNSUITABLE", ["c3:R003"], ["c3:R003"]),  # 모델이 고른 사례는 그대로
    ("SUITABLE", [], []),  # 적합 보고서에는 붙이지 않는다
])
def test_agent_fills_reference_cases_when_model_picks_none(decision, chosen, expected):
    job = make_job()
    cases = ["c1:R001", "c2:R002", "c3:R003"]
    search = search_from_retrieval(response(
        [result(LAW_CHUNK)] + [result(case, "REFERENCE_CASE", "사례", None, "면역력") for case in cases]), job, {})

    def judge(job, evidence):
        return Prediction(sentenceId="s1", decision=decision, violationCode="3" if decision == "UNSUITABLE" else None,
                          rationale="이유", evidenceIds=[f"law:{LAW_CHUNK}"], caseIds=[f"case:{c}" for c in chosen])

    completion = evaluate_search(job, search, judge)
    assert completion["runStatus"] == "SUCCEEDED", completion
    assert [item["caseRef"] for item in completion["report"]["findings"][0]["referenceCases"]] == expected


def enforcement(seq, law, violation):
    return json.dumps({"PRCSCITYPOINT_BSSHNM": "업체", "ADDR": "서울특별시 중구 세종대로 110", "LAWORD_CD_NM": law,
                       "VILTCN": violation, "DSPSCN": "시정명령", "DSPSDTLS_SEQ": seq}, ensure_ascii=False)


def test_agent_skips_enforcement_records_unrelated_to_ads():
    job = make_job()
    unrelated = result("e251:R001", "REFERENCE_CASE", "식품관련법 위반사례_식품안전나라", None,
                       enforcement("1", "식품위생법 제37조(영업허가 등)", "영업시설 전부철거"))
    ad = result("e251:R002", "REFERENCE_CASE", "식품관련법 위반사례_식품안전나라", None,
                enforcement("2", "식품 등의 표시·광고에 관한 법률 제8조", "부당한 광고"))
    casebook = result("book:R003", "REFERENCE_CASE", "식품 등 온라인 부당광고 사례집", None, "면역력 강화 광고")
    search = search_from_retrieval(response([result(LAW_CHUNK), unrelated, ad, casebook]), job, {})

    def judge(job, evidence):
        return Prediction(sentenceId="s1", decision="UNSUITABLE", violationCode="3", rationale="이유",
                          evidenceIds=[f"law:{LAW_CHUNK}"], caseIds=[])

    completion = evaluate_search(job, search, judge)
    assert completion["runStatus"] == "SUCCEEDED", completion
    assert [item["caseRef"] for item in completion["report"]["findings"][0]["referenceCases"]] == [
        "e251:R002", "book:R003"]


def unused_judge(job, search):
    pytest.fail("판정 모델까지 가면 안 됩니다.")


@pytest.mark.parametrize(("status", "targets", "code"), [
    ("FAILED", {"LEGAL_PROVISION": "FAILED", "REFERENCE_CASE": "FAILED"}, "SEARCH_FAILED"),
    ("PARTIAL", {"LEGAL_PROVISION": "FAILED", "REFERENCE_CASE": "FOUND"}, "SEARCH_FAILED"),
    ("NO_MATCH", {"LEGAL_PROVISION": "NO_MATCH", "REFERENCE_CASE": "NO_MATCH"}, "NO_EVIDENCE"),
    ("FOUND", {"LEGAL_PROVISION": "NO_MATCH", "REFERENCE_CASE": "FOUND"}, "NO_EVIDENCE"),  # 사례만으로는 법적 근거가 아님
])
def test_retrieval_status_maps_to_failure_codes(status, targets, code):
    results = [result("e25157ee2a78cbf1:R005006", "REFERENCE_CASE", "사례", None, "면역력")] if targets["REFERENCE_CASE"] == "FOUND" else []
    search = search_from_retrieval(response(results, status, targets), make_job(), {})
    completion = evaluate_search(make_job(), search, unused_judge)
    assert completion["error"]["code"] == code
    assert (completion["error"]["message"], completion["error"]["retryable"]) == FAILURES[code]


def test_malformed_retrieval_response_is_rejected():
    with pytest.raises(ValidationError):
        search_from_retrieval({"schemaVersion": "1.0", "status": "FOUND"}, make_job(), {})


# ---------- 검색 어댑터(src/retrieval/search_evidence.py)와 맞물리는지 ----------

ADAPTER_RECORD = ROOT / "data/data_evaluation/retrieval_poc_runs/search_evidence_adapter_Q01_20261201.json"


def law_judge(job, evidence):
    return Prediction(sentenceId="s1", decision="UNSUITABLE", violationCode="3", rationale="기능성 표현",
                      evidenceIds=[f"law:{LAW_CHUNK}"], caseIds=[])


@pytest.mark.parametrize(("product", "facts", "expected_note"), [
    ({}, [], "확인 필요 정보 — 주원료"),
    ({"mainIngredients": ["콩"]}, [], None),
    ({"mainIngredients": ["콩"], "emphasisPoints": ["제조 방식"]}, [], "확인 필요 정보 — 원산지·제조"),
    ({"mainIngredients": ["콩"], "productCategory": "HEALTH_FUNCTIONAL_FOOD", "recognitionNo": "2023-40"},
     [], "확인 필요 정보 — 개별인정형 원료의 인정번호에 해당하는 증빙"),
    ({"mainIngredients": ["콩"], "productCategory": "HEALTH_FUNCTIONAL_FOOD", "recognitionNo": "2023-40"},
     ["확인된 원료"], None),
])
def test_cp30_product_info_note_preserves_suitable_decision(product, facts, expected_note):
    job = make_job(**product)
    search = search_from_retrieval(response([result(LAW_CHUNK)]), job).model_copy(update={"product_facts": facts})

    def suitable(*_):
        return Prediction(sentenceId="s1", decision="SUITABLE", violationCode=None,
                          rationale="제품 설명입니다.", evidenceIds=[], caseIds=[])

    completion = evaluate_search(job, search, suitable)
    assert completion["runStatus"] == "SUCCEEDED"
    assert completion["report"]["decision"] == "SUITABLE"
    assert completion["report"]["improvementNote"] == expected_note


def test_cp30_product_info_does_not_change_unsuitable_or_missing_law():
    job = make_job()
    search = search_from_retrieval(response([result(LAW_CHUNK)]), job)
    report = evaluate_search(job, search, law_judge)["report"]
    assert report["decision"] == "UNSUITABLE" and report["improvementNote"] is None
    missing_law = search_from_retrieval(response([], status="NO_MATCH"), job)
    completion = evaluate_search(job, missing_law, unused_judge)
    assert completion["error"]["code"] == "NO_EVIDENCE" and "report" not in completion


def test_agent_request_passes_the_adapter_contract_model():
    from src.retrieval.evidence_contract import SearchRequest

    request = retrieval_request(make_job(mainIngredients=["벌꿀"]), date(2026, 12, 1))
    parsed = SearchRequest.model_validate(request)  # 어댑터의 strict 계약 모델
    assert (parsed.claim.text, parsed.asOfDate, parsed.datePolicy) == ("면역력 강화, 피로회복", "2026-12-01", "IN_FORCE")
    assert parsed.topK == {"LEGAL_PROVISION": 5, "REFERENCE_CASE": 3}


def test_adapter_result_object_reaches_report():
    from src.retrieval.evidence_contract import SearchResult

    recorded = SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])
    sent = []

    def search(request):
        sent.append(request)
        return recorded  # 어댑터는 pydantic SearchResult를 돌려준다

    completion = evaluate_with_search(make_job(), search, law_judge, date(2026, 12, 1))
    assert completion["runStatus"] == "SUCCEEDED", completion
    assert sent[0]["claim"]["text"] == "면역력 강화, 피로회복" and sent[0]["asOfDate"] == "2026-12-01"
    finding = completion["report"]["findings"][0]
    assert (finding["violationCode"], finding["sources"][0]["chunkId"]) == ("3", LAW_CHUNK)


def raise_error(request):
    raise RuntimeError("색인 없음")


@pytest.mark.parametrize("search", [raise_error, lambda request: {"schemaVersion": "1.0"}])
def test_search_call_errors_become_search_failed(search):
    completion = evaluate_with_search(make_job(), search, unused_judge, date(2026, 12, 1))
    assert completion["error"]["code"] == "SEARCH_FAILED"


def test_attachments_are_rejected_before_searching():
    job = make_job(attachments=[{"attachmentId": "att_001", "filename": "a.pdf", "url": "https://backend.example.invalid/f"}])
    completion = evaluate_with_search(job, lambda request: pytest.fail("검색하면 안 됩니다."), unused_judge)
    assert completion["error"]["code"] == "INVALID_INPUT"
