"""한 절에 확인된 주장과 확인되지 않은 말이 섞였을 때 근거 하나가 절 전체를 확인해 주지 않는다. 외부 호출 없음."""
import pytest

from src.supervisor import suggestion as s
from test_agent_suggestion import make_job
from test_fact_evidence import GINSENG, fact
from test_fact_state import fv18  # noqa: F401

RECORD = "혈행 개선에 도움을 줄 수 있음(기타기능II)"
FORM = "혈행 개선에 도움을 줄 수 있는 홍삼정"


def read(text, *records):
    out = s.add_unverified_notice({"suggestion": {"text": text, "rationale": ""}}, [fact(r, row=chr(65 + i)) for i, r in enumerate(records)], make_job(**GINSENG))
    return out["verification"]["states"][0], out["claimRecords"][0]


@pytest.mark.parametrize("text", [
    f"단숨에 {FORM}", f"매우 {FORM}", f"크게 {FORM}", f"먹자마자 {FORM}", f"실제로 {FORM}",            # 때·정도·단정
    f"임산부의 {FORM}", f"아이에게도 {FORM}", f"누구에게나 {FORM}",                                   # 대상
    "혈행 개선에 도움을 바로 줄 수 있는 홍삼정", "혈행 개선에 도움을 누구에게나 줄 수 있어요",
    "꾸준히 마시면 혈행 개선에 도움을 줄 수 있습니다", "혈행 개선에 도움을 줄 수 있어 웃어요", "혈행 개선에 도움을 줄 수 있으면 끝"])
def test_words_that_widen_a_confirmed_function_are_not_covered_by_it(text):
    state, record = read(text, RECORD)
    assert state == "DRAFT" and "VERIFIED" not in {c["verdict"] for c in record["analysis"]["clauses"] if "도움" in text[slice(*c["span"])]}


@pytest.mark.parametrize("text", [
    FORM, f"향긋한 {FORM}", f"오늘 만나는 {FORM}", f"친구와 나누는 {FORM}", f"{FORM}을 선물하세요", f"{FORM}과 함께하는 아침",
    "마시면 혈행 개선에 도움을 줄 수 있습니다", "향긋한 한 잔, 혈행 개선에 도움을 줄 수 있습니다", "혈행 개선에 도움을 줄 수 있어요, 오늘도 수고했어요"])
def test_promotion_beside_a_confirmed_function_stays_confirmed(text):
    assert read(text, RECORD)[0] == "VERIFIED"


@pytest.mark.parametrize("text, record", [
    ("냉장 보관하세요", "개봉 전 상온 보관, 개봉 후 냉장 보관하세요"), ("매일 새로 만듭니다", "시음용은 매일 새로 만듭니다"),
    ("안전한 홍삼정", "용기는 안전한 재질이다"), ("직접 달인 홍삼정", "일부 원료는 직접 달인 것")])
def test_a_record_about_something_else_or_under_a_condition_is_not_evidence(text, record):
    assert read(text, record)[0] == "DRAFT"


@pytest.mark.parametrize("text, record", [
    ("냉장 보관하세요", "냉장 보관하세요"), ("개봉 후 냉장 보관하세요", "개봉 후 냉장 보관하세요"), ("매일 새로 만듭니다", "홍삼정은 매일 새로 만듭니다")])
def test_a_record_that_says_the_same_is_evidence(text, record):
    assert read(text, record)[0] == "VERIFIED"


def test_every_letter_of_a_confirmed_clause_is_accounted_for():
    text = f"향긋한 {FORM}"
    clause = read(text, RECORD)[1]["analysis"]["clauses"][0]
    assert clause["rest"][0]["span"] == [0, 3] and all(r["reason"] for r in clause["rest"])
    claims = [{"span": [4, 13], "evidence": ["x"]}]
    with pytest.raises(ValueError):
        s.whole_copy(text, [{**clause, "rest": clause["rest"][:1]}], claims)
