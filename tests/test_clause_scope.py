"""문구 전체를 절마다 읽은 기록과 최초 심의의 제품 사실 확인. 판정·검색은 대역이고 외부 호출은 없다."""
import pytest

from src.guardrail import fv_runtime
from src.supervisor import suggestion as s
from test_agent_suggestion import make_job
from test_fact_evidence import GINSENG, fact
from test_fact_state import PEAR, fv18  # noqa: F401


def read(text, *facts, product=PEAR):
    out = s.add_unverified_notice({"suggestion": {"text": text, "rationale": ""}}, list(facts), make_job(**product))
    clauses = out["claimRecords"][0]["analysis"]["clauses"]
    assert all(c["reason"] for c in clauses)
    assert all(not char.isalnum() or any(a <= i < b for c in clauses for a, b in [c["span"]]) for i, char in enumerate(text))
    return out["verification"]["states"][0], [(text[slice(*c["span"])], c["verdict"]) for c in clauses], out["suggestion"]["rationale"]


@pytest.mark.parametrize("text", ["달콤한 배즙", "오늘도 수고했어요", "친구에게 선물하세요", "추억을 만드는 배즙", "은은하게 퍼지는 향", "캠핑장에서 나눠 먹어요"])
def test_feelings_and_invitations_are_explained_as_no_claim(text):
    state, clauses, _ = read(text)
    assert state == "VERIFIED" and {v for _, v in clauses} == {"NOT_A_CLAIM"}


def test_weather_phrase_is_not_a_vision_claim():
    state, clauses, _ = read("눈 내리는 창가에서 배즙 한 잔")
    assert state == "VERIFIED" and {v for _, v in clauses} == {"NOT_A_CLAIM"}
    assert read("눈이 편안해지는 배즙")[0] == "DRAFT"


@pytest.mark.parametrize("text", ["달린 우리에게 배즙", "여름을 닮은 배즙", "깔끔한 맛에 자꾸 끌려요"])
def test_reader_activity_and_sensory_description_are_not_manufacturing_or_effects(text):
    state, clauses, _ = read(text)
    assert state == "VERIFIED" and {v for _, v in clauses} == {"NOT_A_CLAIM"}


@pytest.mark.parametrize("text", ["달이면 피로가 줄어요", "꿀을 닮은 배즙", "혈행 개선 효과에 끌려요"])
def test_a_product_claim_does_not_borrow_the_role_of_a_reader_or_sensation(text):
    assert read(text)[0] == "DRAFT"


@pytest.mark.parametrize("text", ["두유에 섞어 드세요", "책을 읽으며 한 모금", "친구에게 선물하세요", "가방에 넣고 걸어요"])
def test_reader_roles_in_a_serving_invitation_or_a_daily_scene(text):
    assert read(text)[0] == "VERIFIED"


@pytest.mark.parametrize("text", ["두유를 섞어 만들었어요", "두유에 섞으면 혈압이 내려가요", "매일 두 잔씩 두유에 섞어 드세요", "상온에 넣고 나가요"])
def test_serving_or_a_daily_scene_does_not_remove_claims_or_regimens(text):
    assert read(text)[0] == "DRAFT"


def test_a_verified_intake_is_not_reported_as_a_missing_fact(monkeypatch):
    text = "하루 한 포"
    span = [0, len(text)]
    monkeypatch.setattr(s, "unverified_claims", lambda *args: (
        [], [{"text": text, "span": span, "evidence": ["record"]}],
        [{"span": span, "verdict": "VERIFIED", "reason": "공식 섭취량"}],
    ))
    out = s.add_unverified_notice({"suggestion": {"text": text, "rationale": "추천"}})
    assert out["verification"]["states"] == ["VERIFIED"]
    assert out["suggestion"]["rationale"] == "추천"


@pytest.mark.parametrize("text", [
    "배가 듬뿍", "배 말고는 없어요", "맷돌에 직접 갈았어요", "당을 줄였어요", "열었으면 곧 드셔야 해요", "제일 많이 사는 배즙", "온 식구가 안심하고 먹어요",
    "배가 진하게 들었어요", "배를 통째로 갈았어요"])
def test_a_claim_is_read_from_its_structure(text):
    state, clauses, _ = read(text)
    assert state == "DRAFT" and "UNVERIFIED" in {v for _, v in clauses}


@pytest.mark.parametrize("text", ["배즙으로 숙취를 달래요", "매일 아침 만드는 배즙", "당뇨에 배즙", "누구나 좋아하는 배즙", "믿고 먹는 배즙", "배 한 알이 통째로"])
def test_what_the_structure_cannot_settle_is_held_not_called_false(text):
    state, clauses, note = read(text)
    assert state == "DRAFT" and "NOT_A_CLAIM" not in {v for t, v in clauses if t == text} and "허위" not in note


def test_a_verified_claim_does_not_cover_the_other_clause():
    record = fact("혈행 개선에 도움을 줄 수 있음(기타기능II)")
    state, clauses, _ = read("혈행 개선에 도움을 줄 수 있습니다. 오늘도 수고했어요", record, product=GINSENG)
    assert state == "VERIFIED" and [v for _, v in clauses] == ["VERIFIED", "NOT_A_CLAIM"]
    state, clauses, note = read("혈행 개선에 도움을 줄 수 있습니다. 농부가 고른 뿌리", record, product=GINSENG)
    assert state == "DRAFT" and [v for _, v in clauses][0] == "VERIFIED" and clauses[1][1] != "NOT_A_CLAIM" and "농부" in note


CLAUSE = [{"span": [0, 12], "verdict": "NOT_A_CLAIM", "reason": "감각·느낌"}]
open_ = lambda text, a: {"text": text, "kind": "", "span": [a, a + len(text)], "evidence": []}


@pytest.mark.parametrize("missing, claims, clauses", [
    (["국내산", "새벽"], [open_("국내산", 0)], CLAUSE),                    # 미확인 둘 중 하나의 기록이 빠졌다
    (["국내산"], [open_("국내산", 0), open_("새벽", 4)], CLAUSE),           # 알리지 않은 미확인 기록이 있다
    ([], [], [{**CLAUSE[0], "span": [0, 4]}]),                          # 문구 일부만 읽었다
    ([], [], []), ([], [], [{**CLAUSE[0], "span": [0, 99]}])])
def test_a_partial_reply_is_a_failure(monkeypatch, missing, claims, clauses):
    monkeypatch.setattr(fv_runtime, "request", lambda payload=None: (missing, claims, clauses))
    with pytest.raises(ValueError):
        s.unverified_claims(make_job(**PEAR), "국내산 새벽 배즙 한 잔", [])


def test_the_same_claim_twice_needs_two_records(monkeypatch):
    text = "국내산 배, 국내산 배"
    whole = [{"span": [0, len(text)], "verdict": "UNVERIFIED", "reason": "근거 없음"}]
    monkeypatch.setattr(fv_runtime, "request", lambda payload=None: (["국내산"], [open_("국내산", 0)], whole))
    with pytest.raises(ValueError):
        s.unverified_claims(make_job(**PEAR), text, [])
    monkeypatch.setattr(fv_runtime, "request", lambda payload=None: (["국내산"], [open_("국내산", 0), open_("국내산", 7)], whole))
    assert s.unverified_claims(make_job(**PEAR), text, [])[0] == ["국내산"]


# ---------- 최초 심의 ----------

def screen(text, monkeypatch=None, status=None, product=PEAR, mode="fv18"):
    from src.supervisor.fixed_review import Prediction, evaluate_search
    from src.supervisor.retrieval_evidence import search_from_retrieval
    from test_agent_retrieval_evidence import LAW_CHUNK, response, result
    job = make_job(**{**product, "stage": "AI_SCREENING", "text": text, "baseReport": None, "initialReport": None, "legalOpinion": None, "baseReportRunId": None})
    found = search_from_retrieval(response([result(LAW_CHUNK)], targets={"LEGAL_PROVISION": "FOUND", **({"PRODUCT_FACT": status} if status else {})}), job)
    return evaluate_search(job, found, lambda *_: Prediction(sentenceId="s1", decision="SUITABLE", violationCode=None, rationale="제품 설명입니다.", evidenceIds=[], caseIds=[]))


def test_first_screening_carries_the_same_proof():
    out = screen("달콤한 배즙")
    assert out["verification"]["states"] == ["VERIFIED"] and out["claimRecords"][0]["analysis"]["clauses"] and not out["report"].get("improvementNote")
    out = screen("달콤한 배즙, 냉장 보관하세요")
    assert out["verification"]["states"] == ["DRAFT"] and out["report"]["decision"] == "SUITABLE" and "냉장 보관하세요" in out["report"]["improvementNote"]


def test_a_failed_check_keeps_the_decision_and_holds(monkeypatch):
    """사실 확인 장애로 법령 판정을 버리지 않는다. 조회했더니 없는 것과 조회 실패를 가른다."""
    assert screen("달콤한 배즙", status="NO_MATCH")["verification"]["states"] == ["VERIFIED"]
    failed = screen("달콤한 배즙", status="FAILED")
    monkeypatch.setattr(fv_runtime, "request", lambda payload=None: (_ for _ in ()).throw(RuntimeError("중단")))
    for out in (failed, screen("달콤한 배즙")):
        assert out["runStatus"] == "SUCCEEDED" and out["report"]["decision"] == "SUITABLE"
        assert out["verification"]["states"] == ["DRAFT"] and "claimRecords" not in out and "확인 필요" in out["report"]["improvementNote"]


def test_first_screening_is_unchanged_when_the_check_is_off(monkeypatch):
    monkeypatch.setenv("AGENT_SUGGEST_FINAL_CHECK", "off")
    out = screen("냉장 보관하세요")
    assert "verification" not in out and "claimRecords" not in out
