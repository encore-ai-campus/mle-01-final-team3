"""건강기능식품: 인정 문구를 그대로 쓴 때만 확인된 것으로 보고, 줄여 쓴 추천은 공식 문구로 바꾼다. 외부 호출 없음."""
import pytest

from src.guardrail import registered
from src.guardrail.official_claim import beside, phrase, quoted, rewrite

OFFICIAL = "건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있음"
FACT = {"factText": OFFICIAL, "conditions": ["인정번호 2025-9", "원료명 루테아분말"]}
PRODUCT = registered.product_of("눈편한 루테아", ["루테아분말"], {"INTAKE_METHOD": "1일 1회, 1회 1캡슐"}, category="HEALTH_FUNCTIONAL_FOOD")


@pytest.mark.parametrize("text,ok", [
    ("건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있는 눈편한 루테아", True),
    ("건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있는 루테아", True),
    ("눈편한 루테아, 건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있습니다.", True),
    ("눈 건강에 도움을 줄 수 있는 눈편한 루테아", False),                       # 앞부분을 뺐다
    ("건조한 눈 개선과 눈 건강에 도움을 줄 수 있는 눈편한 루테아", False),        # 바꿔 썼다
    ("온 가족의 건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있는 루테아", False),  # 대상을 덧붙였다
    ("건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있는 최고의 루테아", False),
])
def test_only_the_whole_official_sentence_counts(text, ok):
    spans = quoted(text, [FACT])
    assert bool(spans and beside(text, 0, len(text), spans, PRODUCT) is not None) is ok


@pytest.mark.parametrize("text", ["건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있지 않음", "건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있음에도 부족"])
def test_words_that_turn_the_meaning_are_not_an_ending(text):
    assert quoted(text, [FACT]) == []


@pytest.mark.parametrize("fact,expected", [
    ("관절 건강에 도움을 줄 수 있음(기타기능II)", "관절 건강에 도움을 줄 수 있음"),
    ("노인의 인지능력 저하의 개선에 도움을 줄 수 있음(기타기능II)", "노인의 인지능력 저하의 개선에 도움을 줄 수 있음"),
    ("체지방 감소에 도움을 줄 수 있음. 단, 자료의 수가 제한되어 있음", None),
    ("◆ \"충치발생위험감소\" ◆ 충치 균 성장을 저해", None),
    ("", None),
])
def test_records_with_notes_are_left_alone(fact, expected):
    assert phrase({"factText": fact}) == expected


def test_a_record_with_a_separate_condition_is_not_copied_without_it():
    assert phrase({**FACT, "conditions": [*FACT["conditions"], "섭취대상 60세 이상"]}) is None


@pytest.mark.parametrize("text", ["눈 건강에 도움을 줄 수 있는 눈편한 루테아", "눈 건강을 위한 눈편한 루테아", "건조한 눈 개선에 도움을 줄 수 있는 눈편한 루테아"])
def test_a_shortened_suggestion_becomes_the_official_sentence(text):
    first = rewrite(text, [FACT], PRODUCT)
    assert first == f"눈편한 루테아, {OFFICIAL}" and rewrite(text, [FACT], PRODUCT, {first}) == OFFICIAL


@pytest.mark.parametrize("text", [
    "떨어진 시력까지 회복시켜 주는 눈편한 루테아", "면역력과 눈 건강에 도움을 줄 수 있는 루테아", "하루를 함께하는 눈편한 루테아",
    "아이의 눈 건강에 도움을 줄 수 있는 루테아", "건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있는 눈편한 루테아"])
def test_other_claims_are_not_laundered_into_the_official_sentence(text):
    assert rewrite(text, [FACT], PRODUCT) == text
    assert rewrite(text, [], PRODUCT) == text


def test_a_worker_run_sends_the_official_sentence_unless_the_function_was_skipped(monkeypatch):
    from src.supervisor import review_worker as w
    from src.supervisor.chatbot_agent import Candidate
    from test_agent_suggestion import MemoryStore, make_job, passing_check

    monkeypatch.setenv("AGENT_SUGGEST_FINAL_CHECK", "fv18")
    monkeypatch.setattr(w, "run_final_check", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(w, "suggestion_proof", lambda job, facts, completion: completion)

    def run(**extra):
        checked, sent = [], []
        job = make_job(title="눈편한 루테아", mainIngredients=["루테아분말"], productCategory="HEALTH_FUNCTIONAL_FOOD", recognitionNo="2025-9",
                       text="눈편한 루테아", baseReport=None, legalOpinion=None, **extra)
        w.run_one(MemoryStore(job), job.run_id, None, lambda *_: None, lambda _r, p: sent.append(p), confirmed_facts=lambda _job: [FACT],
                  chatbot_generator=lambda *_: [Candidate("눈 건강에 도움을 줄 수 있는 눈편한 루테아", "이유")],
                  suggest_check=lambda j, t: checked.append(t) or passing_check(j, t), suggest_attempts=1)
        return checked, sent[-1]

    checked, done = run()
    assert checked == [f"눈편한 루테아, {OFFICIAL}"] and OFFICIAL in str(done["suggestion"])      # 바꾼 문구를 검증한다
    checked, _ = run(skippedInfo=["APPROVED_FUNCTION"])
    assert all(OFFICIAL not in text for text in checked)
