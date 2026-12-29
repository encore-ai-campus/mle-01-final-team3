"""판정 일관성 점검(자기성찰 대안): 규칙 네 가지, 판정은 바꾸지 않고 표시만 남긴다."""

import json
from datetime import date

from langgraph.checkpoint.memory import InMemorySaver

from scripts.review_flag_rate import summarize
from src.retrieval.evidence_contract import SearchResult
from src.supervisor.review_checks import RULES, check_report
from src.supervisor.review_graph import evaluate_with_graph, thread_config
from test_agent_retrieval_evidence import ADAPTER_RECORD, law_judge, make_job

AS_OF = "2026-12-01"
AD = "매일 한 스푼 천연벌꿀로 면역력 강화, 피로회복까지 챙기세요."


def law(rid, codes, effective="2025-09-19", quote="3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 광고"):
    return {"resultId": rid, "evidenceType": "LEGAL_PROVISION", "allowedCodes": codes, "effectiveFrom": effective,
            "quote": quote, "citation": "제8조 제1항 제3호"}


def completion(decision="UNSUITABLE", code="3", cited=("law:a",), rationale="'면역력 강화'는 기능성 표현입니다."):
    finding = {"decision": decision, "violationCode": code, "rationale": rationale,
               "sources": [{"evidenceId": rid} for rid in cited]}
    return {"runStatus": "SUCCEEDED", "report": {"findings": [finding]}}


def rules(flags):
    return [f["rule"] for f in flags]


def test_consistent_report_has_no_flags():
    evidence = {"results": [law("law:a", ["3"])]}
    assert check_report(completion(), evidence, AD, AS_OF) == []


def test_code_not_in_one_of_cited_laws():
    evidence = {"results": [law("law:a", ["3"]), law("law:b", ["1-가", "1-라"])]}
    flags = check_report(completion(cited=("law:a", "law:b")), evidence, AD, AS_OF)
    assert rules(flags) == ["CODE_NOT_IN_CITED_LAW"] and flags[0]["evidenceIds"] == ["law:b"]


def test_quote_not_in_ad_but_law_quotes_are_fine():
    evidence = {"results": [law("law:a", ["3"])]}
    assert rules(check_report(completion(rationale="'혈당 개선'을 내세웁니다."), evidence, AD, AS_OF)) == \
        ["QUOTE_NOT_IN_AD"]
    quoting_law = "“건강기능식품으로 인식할 우려”가 있고 '면역력 강화'를 씁니다."
    assert check_report(completion(rationale=quoting_law), evidence, AD, AS_OF) == []
    assert check_report(completion(rationale="따옴표 없는 설명"), evidence, AD, AS_OF) == []
    scattered = {"results": [law("law:a", ["3"], quote="혈당 수치와 체지방 개선에 관한 기준")]}  # '혈당'·'개선'이 따로 있음
    assert rules(check_report(completion(rationale="'혈당 개선'을 내세웁니다."), scattered, AD, AS_OF)) == \
        ["QUOTE_NOT_IN_AD"]
    # 실제 판정 모델 문장(2026-12-15 테스트 서버): 법 조문을 조금 바꿔 인용했다 ("예방ㆍ치료" → "예방 또는 치료")
    real = {"results": [law("law:a", ["1-가"], quote="1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 표시 또는 광고")]}
    rationale = ("광고 문구 '매일 한 스푼 천연벌꿀로 면역력 강화, 피로회복까지 챙기세요.'는 질병과 관련된 효과를 암시합니다. "
                 "이는 '질병의 예방 또는 치료에 효능이 있는 것으로 인식할 우려가 있는 표시 또는 광고'에 해당합니다.")
    assert check_report(completion(code="1-가", rationale=rationale), real, AD, AS_OF) == []



def test_codes_and_evidence_ids_in_quotes_are_not_ad_text():
    # 2026-12-15 dev78 운영 판정 모델: 위반 코드·근거 번호·'fact'를 따옴표로 써서 표시가 23%까지 늘었다
    evidence = {"results": [law("law:a", ["3"])]}
    for rationale in ("위반 유형 '3'에 해당하며 '면역력 강화'를 씁니다.", "근거 'law:426e03491e10c123:B001:R030'과 '5-사'를 봅니다.",
                      "제품 사실 'fact'가 없습니다.", "조항 'R030' 참고."):
        assert check_report(completion(rationale=rationale), evidence, AD, AS_OF) == [], rationale
    # 한글이 아닌 엉뚱한 문장 인용은 계속 잡는다
    odd = completion(rationale="'发酵温度影响微生物'에 따라 판단합니다.")
    assert rules(check_report(odd, evidence, AD, AS_OF)) == ["QUOTE_NOT_IN_AD"]

def test_law_not_in_force_on_review_date():
    evidence = {"results": [law("law:a", ["3"], effective="2027-01-01")]}
    flags = check_report(completion(), evidence, AD, AS_OF)
    assert rules(flags) == ["LAW_NOT_IN_FORCE"] and flags[0]["evidenceIds"] == ["law:a"]


def test_unsuitable_without_law():
    evidence = {"results": [{"resultId": "case:1", "evidenceType": "REFERENCE_CASE", "quote": "사례"}]}
    assert rules(check_report(completion(cited=()), evidence, AD, AS_OF)) == ["UNSUITABLE_WITHOUT_LAW"]


def test_suitable_and_failed_runs_are_not_flagged_for_code():
    evidence = {"results": [law("law:a", ["3"])]}
    assert check_report(completion(decision="SUITABLE", code=None, rationale="설명"), evidence, AD, AS_OF) == []
    assert check_report({"runStatus": "FAILED", "error": {}}, evidence, AD, AS_OF) == []


def test_graph_keeps_completion_and_saves_flags():
    record = SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])
    saver, job = InMemorySaver(), make_job()
    expected = evaluate_with_graph(make_job(), lambda request: record, law_judge, date(2026, 12, 1))
    completion_ = evaluate_with_graph(job, lambda request: record, law_judge, date(2026, 12, 1), checkpointer=saver)
    assert completion_ == expected  # 점검은 판정 결과를 바꾸지 않는다
    saved = saver.get_tuple(thread_config(job)).checkpoint["channel_values"]
    assert isinstance(saved["review_flags"], list)
    json.dumps(saved["review_flags"], ensure_ascii=False)


def test_flags_are_sent_in_report_without_changing_decision(monkeypatch):
    record = SearchResult.model_validate(json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"])
    plain = evaluate_with_graph(make_job(), lambda request: record, law_judge, date(2026, 12, 1))
    original_flags = plain["report"].pop("legalCheckFlags")
    assert rules(original_flags) == ["LAW_VALIDITY_UNKNOWN"]

    flag = {"rule": "QUOTE_NOT_IN_AD", "message": "판정 이유가 짚은 표현이 광고 문구에 없습니다.", "evidenceIds": []}
    monkeypatch.setattr("src.supervisor.review_graph.check_report", lambda *args: [flag])
    flagged = evaluate_with_graph(make_job(), lambda request: record, law_judge, date(2026, 12, 1))
    assert flagged["report"].pop("legalCheckFlags") == [*original_flags, flag]
    assert flagged == plain

def test_extra_checks_are_off_by_default(monkeypatch):
    monkeypatch.delenv("AGENT_REVIEW_EXTRA_CHECKS", raising=False)
    evidence = {"results": [law("law:a", ["3"])]}
    done = completion("SUITABLE", None, (), "별표 1 제3호나목에 해당한다. 실제 내용량이 500g이다.")
    assert check_report(done, evidence, AD, AS_OF) == []


def test_rationale_against_suitable_decision(monkeypatch):
    monkeypatch.setenv("AGENT_REVIEW_EXTRA_CHECKS", "on")
    evidence = {"results": [law("law:a", ["3"])]}

    def check(rationale):
        return rules(check_report(completion("SUITABLE", None, (), rationale), evidence, AD, AS_OF))

    assert check("보존료를 쓰지 않았다는 내용이라 제2조 제3호나목에 해당한다.") == ["RATIONALE_AGAINST_DECISION"]
    assert check("별표 1 제1호나목에 해당하지 않는다.") == []
    assert check("별표 1 제3호 단서에 해당한다.") == []  # 단서에 해당하면 금지에서 빠지므로 적합과 맞다
    assert check("별표 1 제3호라목에 해당한다. 단서에 따라 제외된다.") == []


def test_rationale_code_differs_from_violation_code(monkeypatch):
    monkeypatch.setenv("AGENT_REVIEW_EXTRA_CHECKS", "on")
    evidence = {"results": [law("law:a", ["4-다"])]}

    def check(rationale):
        return rules(check_report(completion(code="4-다", rationale=rationale), evidence, AD, AS_OF))

    assert check("객관적 근거가 없다. 제2호다목에 해당한다.") == ["RATIONALE_CODE_MISMATCH"]
    assert check("별표 1 제4호다목에 해당한다.") == []
    assert check("고시 제2조 제3호나목에 해당한다.") == []  # 고시의 호는 별표 1의 호가 아니다
    assert check("별표 1 제2호다목에 해당하지 않는다. 별표 1 제4호다목에 해당한다.") == []


def test_fact_claim_without_product_facts(monkeypatch):
    monkeypatch.setenv("AGENT_REVIEW_EXTRA_CHECKS", "on")
    evidence = {"results": [law("law:a", ["3"])]}
    done = completion("SUITABLE", None, (), "실제 내용량이 500g이라 사실과 같다.")
    assert rules(check_report(done, evidence, AD, AS_OF)) == ["FACT_NOT_PROVIDED"]
    assert check_report(done, {**evidence, "productFacts": ["내용량 500g"]}, AD, AS_OF) == []
    # 광고 문구를 옮긴 앞부분의 '실제 원재료'는 모델의 주장이 아니다
    quoted = completion("SUITABLE", None, (), "「실제 원재료 그대로」: 맛만 말한다.")
    assert check_report(quoted, evidence, "실제 원재료 그대로", AS_OF) == []

def test_flag_rate_summary():
    ok = {"completion": {"runStatus": "SUCCEEDED"}, "review_flags": []}
    flagged = {"completion": {"runStatus": "SUCCEEDED"},
               "review_flags": [{"rule": "QUOTE_NOT_IN_AD"}, {"rule": "QUOTE_NOT_IN_AD"}]}
    failed = {"completion": {"runStatus": "FAILED"}, "review_flags": []}
    old = {"completion": {"runStatus": "SUCCEEDED"}}  # 점검 전 실행은 세지 않는다
    result = summarize([ok, ok, ok, flagged, failed, old])
    assert (result["checked"], result["flagged"], result["rate"]) == (4, 1, 0.25)
    assert result["byRule"]["QUOTE_NOT_IN_AD"] == 1 and set(result["byRule"]) == set(RULES)
