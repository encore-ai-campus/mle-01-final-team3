"""제품 사실 근거의 연결: 실제 기록 모양, 겹치는 낱말, 부정, 기준량, 읽고도 버려지던 주장. 외부 호출 없음."""
import pytest

from src.guardrail import fv_runtime
from src.supervisor.suggestion import add_unverified_notice, bound_claims
from test_agent_suggestion import make_job
from test_fact_state import PEAR, fv18  # noqa: F401

GINSENG = dict(title="홍삼정", mainIngredients=["홍삼농축액"], productCategory="HEALTH_FUNCTIONAL_FOOD", recognitionNo="2020-1",
               additionalProductInfo={})


def fact(text, row="A", number="2020-1", name="홍삼농축액", version="v1"):
    """검색기가 돌려주는 모양. 조건에는 늘 인정번호와 원료명이 있다."""
    return {"factText": text, "conditions": [f"인정번호 {number}", f"원료명 {name}"], "_source": ["doc", f"doc:{row}", version]}


def made(text, *facts, product=GINSENG):
    out = add_unverified_notice({"suggestion": {"text": text, "rationale": ""}}, list(facts), make_job(**product))
    claims = out["claimRecords"][0]["claims"]
    assert all(c["span"] is None or text[slice(*c["span"])] == c["text"] for c in claims)
    return out["verification"]["states"][0], claims


@pytest.mark.parametrize("text, record", [
    ("하루 500mg", "1일 섭취량 500mg"), ("하루 0.5g", "1일 섭취량 500mg"), ("1일 섭취량 0.5g", "1일 섭취량 500mg"),
    ("하루 오백 밀리그램", "1일 섭취량 500mg"), ("1정당 0.5g", "1정당 500mg"), ("100g당 0.5g", "100g당 500mg"),
    ("하루 300~500mg", "1일 섭취량 300~500mg"), ("중국산 홍삼농축액", "중국산 홍삼농축액을 쓴다")])
def test_the_same_relation_in_a_real_record_is_confirmed(text, record):
    done, claims = made(text, fact(record))
    assert done == "VERIFIED" and claims and all(c["evidence"] == ["doc:A@v1"] for c in claims)


@pytest.mark.parametrize("text, record", [
    ("하루 500mg이 아닙니다", "1일 섭취량 500mg"), ("하루 500mg 이상", "1일 섭취량 500mg"), ("1회 500mg", "1일 섭취량 500mg"),
    ("100g당 5g", "총 내용량 5g"), ("2정당 500mg", "1정당 500mg"), ("하루 500mg", "1일 섭취량 300~500mg"),
    ("국산 홍삼농축액", "중국산 홍삼농축액을 쓴다"), ("중국산 홍삼농축액", "중국산 홍삼농축액이 아님"),
    ("혈행 개선에 도움을 줄 수 있습니다", "혈행 개선에 도움을 주지 않음"),
    ("혈행 개선에 도움을 주지 않습니다", "혈행 개선에 도움을 줄 수 있음"),
    ("하루 2020mg", "1일 섭취량 500mg")])
def test_near_words_do_not_confirm(text, record):
    assert made(text, fact(record))[0] == "DRAFT"


def test_each_repeated_figure_has_its_own_place():
    text = "하루 500mg, 홍삼농축액 500mg"
    done, claims = made(text, fact("1일 섭취량 500mg"))
    assert done == "DRAFT"
    assert [(c["span"], bool(c["evidence"])) for c in claims] == [([3, 8], True), ([16, 21], False)]
    done, claims = made(text, fact("1일 섭취량 500mg"), fact("홍삼농축액 500mg", "B"))
    assert done == "VERIFIED" and [c["evidence"] for c in claims] == [["doc:A@v1"], ["doc:B@v1"]]


def test_the_name_that_opens_the_copy_is_not_part_of_the_function():
    record = fact("전립선 건강의 유지에 도움을 줄 수 있음(기타기능II)")
    assert made("푸른솔정, 전립선 건강의 유지에 도움을 줄 수 있습니다", record, product={**GINSENG, "title": "푸른솔정"})[0] == "VERIFIED"
    assert made("푸른솔정, 기억력 개선에 도움을 줄 수 있습니다", record, product={**GINSENG, "title": "푸른솔정"})[0] == "DRAFT"


@pytest.mark.parametrize("text, kind", [
    ("배를 담은 배즙", "원료 함유"), ("배로 만든 배즙", "원료 함유"), ("배가 들어 있어요", "원료 함유"),
    ("냉장 보관하세요", "보관·기간"), ("개봉 후 냉장 보관", "보관·기간"), ("상온에서도 보관할 수 있어요", "보관·기간"),
    ("매일 새로 만듭니다", "제조"), ("안전한 배즙", "안전성"), ("인체에 무해합니다", "안전성")])
def test_a_statement_without_evidence_is_not_taken_for_no_claim(text, kind):
    done, claims = made(text, product=PEAR)
    assert done == "DRAFT" and kind in {c["kind"] for c in claims}


@pytest.mark.parametrize("text", ["배의 진한 맛", "배 향이 좋은 배즙", "보관하기 편한 배즙", "매일 만나는 배즙", "추억을 만드는 배즙",
                                  "배즙으로 채우는 오후", "한 번 맛보면 또 생각나요"])
def test_plain_copy_stays_without_a_claim(text):
    assert made(text, product=PEAR) == ("VERIFIED", [])


# ---------- 검증기의 응답이 온전하지 않으면 상태를 만들지 않는다 ----------

OK = {"text": "500mg", "kind": "수치", "span": [3, 8], "evidence": ["doc:A@v1"]}


@pytest.mark.parametrize("missing, claims", [
    ([], [{**OK, "evidence": ["doc:Z@v1"]}]),               # 조회하지 않은 레코드
    ([], [{**OK, "evidence": ["doc:A@v2"]}]),               # 다른 판본
    ([], [{**OK, "span": [0, 5]}]), ([], [{**OK, "span": [3, 99]}]), ([], [{**OK, "span": None}]),
    (["500mg"], []), (["500mg"], [OK]),                      # 근거 없는 주장의 기록이 빠졌다
    ([], [{**OK, "evidence": []}])])
def test_a_broken_reply_is_a_failure(monkeypatch, missing, claims):
    monkeypatch.setattr(fv_runtime, "request", lambda payload=None: (missing, claims))
    with pytest.raises(ValueError):
        made("하루 500mg", fact("1일 섭취량 500mg"))


def test_a_whole_reply_is_accepted():
    assert bound_claims("하루 500mg", [], [OK], [fact("1일 섭취량 500mg")]) == [OK]
    assert bound_claims("맛있는 정", [], [], []) == []
