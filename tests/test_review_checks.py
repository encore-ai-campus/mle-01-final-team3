"""판정 일관성 점검(자기성찰 대안): 규칙 네 가지, 판정은 바꾸지 않고 표시만 남긴다."""

import json
import pytest

from datetime import date

from langgraph.checkpoint.memory import InMemorySaver

from scripts.review_flag_rate import summarize
from src.retrieval.evidence_contract import SearchResult
from src.supervisor.nutrient_amount import nutrient_without_amount
from src.supervisor.preservative_claim import banned_preservative_claim, preservative_term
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


def nutrient_flags(ad, decision="SUITABLE", category="GENERAL_FOOD"):
    evidence = {"request": {"productCategory": category}, "results": [law("law:a", ["3"])]}
    done = completion(decision, None if decision == "SUITABLE" else "3", () if decision == "SUITABLE" else ("law:a",), "설명")
    return rules(check_report(done, evidence, ad, AS_OF))


def test_nutrient_function_without_amount(monkeypatch):
    ad = "망간은 에너지 이용에 필요합니다, 망간을 더한 현미 누룽지"
    monkeypatch.delenv("AGENT_REVIEW_NUTRIENT_CHECK", raising=False)
    assert nutrient_flags(ad) == []  # 기본은 꺼짐
    monkeypatch.setenv("AGENT_REVIEW_NUTRIENT_CHECK", "on")
    assert nutrient_flags(ad) == ["NUTRIENT_AMOUNT_MISSING"]
    assert nutrient_flags(ad, category="CHILDREN_PREFERRED_FOOD") == ["NUTRIENT_AMOUNT_MISSING"]
    assert nutrient_flags(ad, category="HEALTH_FUNCTIONAL_FOOD") == []
    assert nutrient_flags(ad, decision="UNSUITABLE") == []  # 이미 부적합이면 더 표시하지 않는다


def test_nutrient_without_amount_finds_the_described_nutrient():
    for ad, name in [
        ("비타민 B1은 탄수화물과 에너지 대사에 필요합니다", "비타민B1"),
        ("유해산소로부터 세포를 보호하는 데 필요한 구리, 코코아 한 잔에 넉넉히 넣었어요", "구리"),
        ("칼슘은 뼈 형성에 필요해요. 한 컵에 비타민D 5μg", "칼슘"),  # 다른 영양성분의 함량
        ("망간은 에너지 이용에 필요합니다, 망간 1.5㎎을 더한 누룽지", None),
        ("유해산소로부터 세포를 보호하는 데 필요한 구리, 코코아 한 잔에 0.4mg 넣었어요", None),
        ("단백질 대사에 필요한 비타민B6 1mg 함유", None),
        ("비타민D를 넣어 부드럽게 발효한 플레인 요구르트", None),  # 기능을 말하지 않는다
        ("하루에 필요한 비타민을 한 병에", None),
        ("너구리 모양 과자, 신선함 유지에 도움", None),
    ]:
        assert nutrient_without_amount(ad) == name, ad


def preservative_flags(ad, decision="SUITABLE", title="제목"):
    evidence = {"request": {"productCategory": "GENERAL_FOOD", "title": title}, "results": [law("law:a", ["5-카"])]}
    done = completion(decision, None if decision == "SUITABLE" else "5-카",
                      () if decision == "SUITABLE" else ("law:a",), "설명")
    return rules(check_report(done, evidence, ad, AS_OF))


def test_preservative_claim_on_banned_food(monkeypatch):
    ad = "보존료 무첨가라 믿고 먹는 배추김치"
    monkeypatch.delenv("AGENT_REVIEW_PRESERVATIVE_CHECK", raising=False)
    assert preservative_flags(ad) == ["PRESERVATIVE_CLAIM_ON_BANNED_FOOD"]  # 기본은 켜짐
    for value in ("off", "0", "False", " no "):
        monkeypatch.setenv("AGENT_REVIEW_PRESERVATIVE_CHECK", value)
        assert preservative_flags(ad) == [], value
    for value in ("on", ""):  # 빈 값은 설정하지 않은 것과 같다
        monkeypatch.setenv("AGENT_REVIEW_PRESERVATIVE_CHECK", value)
        assert preservative_flags(ad) == ["PRESERVATIVE_CLAIM_ON_BANNED_FOOD"], value
    assert preservative_flags(ad, decision="UNSUITABLE") == []  # 이미 부적합이면 더 표시하지 않는다
    assert preservative_flags("보존료 무첨가", title="생칼국수 상세페이지") == ["PRESERVATIVE_CLAIM_ON_BANNED_FOOD"]
    assert preservative_flags("보존료 무첨가", title="딸기잼 상세페이지") == []


def test_banned_preservative_claim_foods():
    for ad, food in [
        ("쫄면 사리 2인분, 보존료는 한 방울도 쓰지 않았습니다", "면류"),
        ("보존료 0% 김치", "김치"),
        ("無보존료 만두피", "만두피"),
        ("무보존료 양념 불고기", "양념육류"),
        ("보존료 제로 돼지 목살 포장육", "포장육"),
        ("보존료를 넣지 않고 졸인 딸기잼", None),  # 보존료를 쓸 수 있는 식품
        ("보존료 무첨가 슬라이스 치즈", None),
        ("보존료 무첨가 김치찌개", None),  # 김치가 아니라 다른 식품
        ("보존료 무첨가 파스타 소스", None),
        ("아이라면 누구나 좋아하는 무보존료 주스", None),
        ("쫄깃한 생칼국수", None),  # 보존료 이야기가 없다
        ("보존료 10% 줄인 김치", None),  # 없다는 표현이 아니다
    ]:
        assert banned_preservative_claim(ad) == food, ad


def test_preservative_term(monkeypatch):
    monkeypatch.delenv("AGENT_REVIEW_PRESERVATIVE_CHECK", raising=False)
    for ad in ("무방부제 된장", "방부제 무첨가 간장", "방부제를 넣지 않은 딸기잼", "방 부 제 걱정 없는 식빵"):  # 식품 종류와 관계없다
        assert preservative_term(ad) and preservative_flags(ad) == ["PRESERVATIVE_TERM"], ad
    assert preservative_flags("방부제 무첨가 배추김치") == ["PRESERVATIVE_CLAIM_ON_BANNED_FOOD", "PRESERVATIVE_TERM"]
    assert preservative_flags("방부제 무첨가 간장", decision="UNSUITABLE") == []  # 이미 부적합이면 더 표시하지 않는다
    for ad in ("보존료 무첨가 간장", "방부 제거 공정", ""):
        assert not preservative_term(ad), ad
    monkeypatch.setenv("AGENT_REVIEW_PRESERVATIVE_CHECK", "off")
    assert preservative_flags("방부제 무첨가 간장") == []


def test_flag_rate_summary():
    ok = {"completion": {"runStatus": "SUCCEEDED"}, "review_flags": []}
    flagged = {"completion": {"runStatus": "SUCCEEDED"},
               "review_flags": [{"rule": "QUOTE_NOT_IN_AD"}, {"rule": "QUOTE_NOT_IN_AD"}]}
    failed = {"completion": {"runStatus": "FAILED"}, "review_flags": []}
    old = {"completion": {"runStatus": "SUCCEEDED"}}  # 점검 전 실행은 세지 않는다
    result = summarize([ok, ok, ok, flagged, failed, old])
    assert (result["checked"], result["flagged"], result["rate"]) == (4, 1, 0.25)
    assert result["byRule"]["QUOTE_NOT_IN_AD"] == 1 and set(result["byRule"]) == set(RULES)


@pytest.mark.parametrize(("category", "decision", "code", "rationale", "flagged"), [
    ("CHILDREN_PREFERRED_FOOD", "UNSUITABLE", "4-나", "인정되지 않은 기능성이다.", True),
    ("GENERAL_FOOD", "UNSUITABLE", "5-아", "인정 내용을 바꿨다.", True),
    ("HEALTH_FUNCTIONAL_FOOD", "UNSUITABLE", "3", "기능성을 나타낸다.", True),
    ("HEALTH_FUNCTIONAL_FOOD", "UNSUITABLE", "4-나", "인정되지 않은 기능성이다.", False),
    ("GENERAL_FOOD", "UNSUITABLE", "3", "기능성을 나타낸다.", False),
    ("GENERAL_FOOD", "SUITABLE", None, "별표 1 제1호 단서 제2호에 해당한다.", True),
    ("HEALTH_FUNCTIONAL_FOOD", "SUITABLE", None, "별표 1 제3호 단서 가목에 해당한다.", True),
    ("GENERAL_FOOD", "SUITABLE", None, "별표 1 제3호 단서 가목에 해당한다.", False),
    ("GENERAL_FOOD", "SUITABLE", None, "제1호 단서가 적용되지 않는다.", False),
    (None, "UNSUITABLE", "4-나", "인정되지 않은 기능성이다.", False),
])
def test_clause_must_apply_to_the_product_category(monkeypatch, category, decision, code, rationale, flagged):
    from src.supervisor.review_checks import check_report
    finding = {"decision": decision, "violationCode": code, "rationale": rationale, "sources": []}
    args = ({"runStatus": "SUCCEEDED", "report": {"findings": [finding]}},
            {"request": {"productCategory": category}, "results": [], "productFacts": ["x"]}, "광고", "2026-12-31")
    monkeypatch.setenv("AGENT_REVIEW_EXTRA_CHECKS", "on")
    assert ("CLAUSE_NOT_FOR_PRODUCT" in {f["rule"] for f in check_report(*args)}) is flagged
    monkeypatch.delenv("AGENT_REVIEW_EXTRA_CHECKS")
    assert "CLAUSE_NOT_FOR_PRODUCT" not in {f["rule"] for f in check_report(*args)}
