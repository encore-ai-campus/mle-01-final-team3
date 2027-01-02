"""게시 조건은 최초 심의와 재심의가 같고, 목록·상세·게시 요청이 같은 답을 낸다. 문구 전체를 분석한 기록이 있을 때만 '주장 없음'이 게시로 이어진다."""
import pytest

from app.core.config import settings
from tests.helpers import API, complete, detail, new_review, report
from tests.test_fact_binding import V, recheck
from tests.test_review_flow import _send_to_legal_with_opinion
from tests.test_stable_contract import CLAIM, COPY, bound
from tests.test_suggestion_api import ok, rev  # noqa: F401

PLAIN = "향긋한 아침 한 잔"


def read(text, *clauses, claims=()):
    """(시작, 끝, 판정) 목록으로 분석 기록을 만든다."""
    record = bound(text, *claims)[0]
    return [{**record, "analysis": {"version": "clause-1", "clauses": [
        {"span": [a, b], "verdict": v, "reason": "감각·느낌", **({"rest": rest(a, b, claims)} if v == "VERIFIED" else {})} for a, b, v in clauses]}}]


def rest(a, b, claims):
    """근거가 덮지 못한 자리."""
    cuts = [a, *(x for c in claims for x in c.get("span") or ()), b]
    return [{"span": [x, y], "reason": "감각·느낌"} for x, y in zip(cuts[::2], cuts[1::2]) if x < y]


WHOLE = read(PLAIN, (0, len(PLAIN), "NOT_A_CLAIM"))


@pytest.fixture
def required(monkeypatch):
    monkeypatch.setattr(settings, "publish_fact_check", "required")


def first(mkt, agent_http, text=PLAIN, records=None, proof=True, title="면역력 강화 음료 광고", **sent):
    """최초 심의를 적합으로 끝내고 법무 의견을 받는다. 목록·상세·게시 요청이 같은 답을 내는지 보고 그 답을 돌려준다."""
    review, run = new_review(mkt, title, text=text)
    ok(complete(agent_http, run, review, report=report("SUITABLE"), **({"verification": {"states": ["VERIFIED"], "version": V}} if proof else {}),
                **({"claimRecords": records} if records else {}), **sent))
    _send_to_legal_with_opinion(review, run, mkt.user_id, "법무 검토 의견")
    now = detail(mkt, review)
    can = "PUBLISH" in now["allowedActions"]
    row = next(x for x in mkt.get(f"{API}/reviews", params={"size": 100}).json()["items"] if x["reviewId"] == review)
    assert ("PUBLISH" in row["allowedActions"]) == can and "RUN_RA" in now["allowedActions"]       # 보류해도 고쳐서 다시 심의할 수 있다
    assert now["report"]["decision"] == "SUITABLE"                                                 # 사실 확인이 판정을 바꾸지 않는다
    asked = mkt.post(f"{API}/reviews/{review}/close", json={"closeType": "PUBLISHED", "publishedText": now["report"]["reviewedText"]}).status_code
    assert asked == (200 if can else 409)
    return can, now


@pytest.mark.parametrize("mode", ["off", "required"])
def test_a_fully_read_copy_without_claims_can_be_published(mkt, agent_http, monkeypatch, mode):
    monkeypatch.setattr(settings, "publish_fact_check", mode)
    assert first(mkt, agent_http, records=WHOLE)[0]


HALF = PLAIN.index("아침")


@pytest.mark.parametrize("mode", ["off", "required"])
@pytest.mark.parametrize("records", [
    read(PLAIN, (0, HALF, "NOT_A_CLAIM")),                                            # 앞부분만 분석했다
    read(PLAIN, (0, HALF, "NOT_A_CLAIM"), (HALF, len(PLAIN), "UNCLEAR")),              # 정하지 못한 절이 남았다
    read(PLAIN, (0, HALF, "NOT_A_CLAIM"), (HALF, len(PLAIN), "UNVERIFIED")),
    read(PLAIN, (0, 99, "NOT_A_CLAIM")),                                              # 위치가 문구 밖이다
    read(PLAIN, (0, len(PLAIN), "VERIFIED")),                                         # 확인했다면서 근거가 없다
    read("다른 문구", (0, 5, "NOT_A_CLAIM"))])                                          # 다른 문구를 분석했다
def test_a_partial_or_mismatched_reading_holds(mkt, agent_http, monkeypatch, records, mode):
    monkeypatch.setattr(settings, "publish_fact_check", mode)
    assert not first(mkt, agent_http, records=records)[0]


def test_one_verified_claim_does_not_cover_the_rest(mkt, agent_http, required):
    text = COPY + ", 오늘도 고마웠어요"
    claim = {**CLAIM, "text": COPY, "span": [0, len(COPY)]}
    n = len(COPY)
    assert not first(mkt, agent_http, text, read(text, (0, n, "VERIFIED"), (n, len(text), "UNCLEAR"), claims=[claim]))[0]
    assert not first(mkt, agent_http, text, read(text, (0, n, "VERIFIED"), claims=[claim]))[0]
    assert first(mkt, agent_http, text, read(text, (0, n, "VERIFIED"), (n, len(text), "NOT_A_CLAIM"), claims=[claim]))[0]


@pytest.mark.parametrize("mode", ["off", "required"])
@pytest.mark.parametrize("change", [lambda r: r.pop("rest"), lambda r: r["rest"].pop(), lambda r: r["rest"][-1]["span"].__setitem__(1, 99),
                                    lambda r: r["rest"][-1]["span"].__setitem__(0, 0)])      # 없음, 일부, 문구 밖, 근거 자리와 겹침
def test_evidence_for_a_part_does_not_confirm_the_whole_clause(mkt, agent_http, monkeypatch, mode, change):
    monkeypatch.setattr(settings, "publish_fact_check", mode)
    text = CLAIM["text"] + "는 달콤한 한 잔"
    records = read(text, (0, len(text), "VERIFIED"), claims=[{**CLAIM, "span": [0, len(CLAIM["text"])]}])
    assert first(mkt, agent_http, text, records)[0]
    change(records[0]["analysis"]["clauses"][0])
    assert not first(mkt, agent_http, text, records)[0]


FACT, FORM = "혈행 개선에 도움", "을 줄 수 있는 홍삼정"


def told(text, *extra, fact=FACT, clause=None, **more):
    """Agent가 확인한 절이라고 보내고, 근거 밖의 말을 모두 '주장이 아닌 말'로 적은 통지."""
    at = text.index(fact)
    claim = {"text": fact, "kind": "기능성", "span": [at, at + len(fact)], "evidence": ["chunk-1@v1"], **more}
    return read(text, clause or (0, len(text), "VERIFIED"), *extra, claims=[claim])


@pytest.mark.parametrize("mode", ["off", "required"])
@pytest.mark.parametrize("text", [
    f"단숨에 {FACT}{FORM}", f"임산부의 {FACT}{FORM}", f"누구에게나 {FACT}{FORM}", f"아침에 {FACT}{FORM}", f"의사가 고른 {FACT}{FORM}",
    f"{FACT}을 바로 줄 수 있는 홍삼정", f"{FACT}을 줍니다", f"{FACT}을 줄 수 있어 병원에 안 가요", f"{FACT}을 줄 수 있는 6년근 홍삼정", f"{FACT}을 줄 수 있는 순수한 홍삼정",
    f"처음 듣는 말 {FACT}{FORM}"])
def test_an_unproved_word_is_not_excused_by_the_reason_the_agent_wrote(mkt, agent_http, monkeypatch, text, mode):
    """Agent가 미검증 주장을 rest에 잘못 넣어도 백엔드가 그 말을 다시 읽어 보류한다. 모르는 말도 보류한다."""
    monkeypatch.setattr(settings, "publish_fact_check", mode)
    assert not first(mkt, agent_http, text, told(text), title="홍삼정")[0]


@pytest.mark.parametrize("text", [f"{FACT}{FORM}", f"향긋한 {FACT}{FORM}", f"오늘 만나는 {FACT}{FORM}", f"홍삼정을 마시면 {FACT}을 줄 수 있습니다", f"{FACT}{FORM}을 선물하세요"])
def test_promotion_beside_the_evidence_is_still_published(mkt, agent_http, required, text):
    assert first(mkt, agent_http, text, told(text), title="홍삼정")[0]


def test_words_carried_over_from_the_record_need_the_record_sentence(mkt, agent_http, required):
    text = "지구성 운동 시 피로개선에 도움을 줄 수 있음"
    for quote, open_ in ((text, True), (None, False), ("피로개선에 도움을 줄 수 있음", False)):
        records = told(text, fact="피로개선에 도움")
        for part in records[0]["analysis"]["clauses"][0]["rest"]:
            part["quote"] = quote
        assert first(mkt, agent_http, text, records)[0] is open_


@pytest.mark.parametrize("text", ["1포 80ml 배즙", "면역력에 좋은 배즙", "국내산 배즙", "Best choice", "혈행 개선에 도움을 줄 수 있습니다"])
def test_a_clause_called_no_claim_is_held_when_it_names_something_checkable(mkt, agent_http, required, text):
    assert not first(mkt, agent_http, text, read(text, (0, len(text), "NOT_A_CLAIM")), title="배즙")[0]


def test_a_product_name_is_not_a_claim_by_itself(mkt, agent_http, required):
    assert first(mkt, agent_http, "건강한 하루 배즙 한 잔", read("건강한 하루 배즙 한 잔", (0, 13, "NOT_A_CLAIM")), title="건강한 하루 배즙")[0]


def test_missing_proof_holds_only_when_required(mkt, agent_http, monkeypatch):
    """이전 Agent나 확인을 끈 Agent는 기록을 보내지 않는다. 요구하지 않으면 지금과 같고, 요구하면 '주장 없음'으로 읽지 않는다."""
    old = bound(PLAIN)        # 분석 기록이 없는 예전 모양
    for sent, off in ((dict(proof=False), True), (dict(records=old), True), (dict(records=None), False)):
        monkeypatch.setattr(settings, "publish_fact_check", "off")
        assert first(mkt, agent_http, **sent)[0] is off
        monkeypatch.setattr(settings, "publish_fact_check", "required")
        assert not first(mkt, agent_http, **sent)[0]


def test_reports_made_before_the_gate_are_held(mkt, agent_http, monkeypatch):
    review, run = new_review(mkt, text=PLAIN)
    ok(complete(agent_http, run, review, report=report("SUITABLE")))
    _send_to_legal_with_opinion(review, run, mkt.user_id, "법무 검토 의견")
    assert "PUBLISH" in detail(mkt, review)["allowedActions"]
    monkeypatch.setattr(settings, "publish_fact_check", "required")
    assert detail(mkt, review)["allowedActions"] == ["RUN_RA", "CANCEL"]
    assert mkt.post(f"{API}/reviews/{review}/close", json={"closeType": "PUBLISHED"}).status_code == 409


def test_publishing_compares_the_submitted_copy(mkt, agent_http, required):
    review, run = new_review(mkt, text=PLAIN)
    ok(complete(agent_http, run, review, report=report("SUITABLE"), verification={"states": ["VERIFIED"], "version": V}, claimRecords=WHOLE))
    _send_to_legal_with_opinion(review, run, mkt.user_id, "법무 검토 의견")
    url = f"{API}/reviews/{review}/close"
    assert mkt.post(url, json={"closeType": "PUBLISHED"}).status_code == 409
    assert mkt.post(url, json={"closeType": "PUBLISHED", "publishedText": " "}).status_code == 409
    assert mkt.post(url, json={"closeType": "PUBLISHED", "publishedText": PLAIN + ", 냉장 보관하세요"}).status_code == 409
    assert mkt.post(url, json={"closeType": "PUBLISHED", "publishedText": PLAIN}).status_code == 200


def test_stale_copy_proof_is_held_in_all_publish_paths(mkt, agent_http, required):
    from app.core.db import SessionLocal
    from app.models import Report

    review, run = new_review(mkt, text=PLAIN)
    ok(complete(agent_http, run, review, report=report("SUITABLE"), verification={"states": ["VERIFIED"], "version": V}, claimRecords=WHOLE))
    _send_to_legal_with_opinion(review, run, mkt.user_id, "법무 검토 의견")
    with SessionLocal() as db:
        db.get(Report, run).reviewed_text += ", 냉장 보관하세요"
        db.commit()
    assert "PUBLISH" not in detail(mkt, review)["allowedActions"]
    row = next(i for i in mkt.get(f"{API}/reviews?size=100").json()["items"] if i["reviewId"] == review)
    assert "PUBLISH" not in row["allowedActions"]
    assert mkt.post(f"{API}/reviews/{review}/close", json={"closeType": "PUBLISHED", "publishedText": PLAIN}).status_code == 409


def test_the_hold_tells_where_and_why(mkt, agent_http, required):
    now = first(mkt, agent_http, records=read(PLAIN, (0, HALF, "NOT_A_CLAIM"), (HALF, len(PLAIN), "UNCLEAR")))[1]
    told = next(f["message"] for f in now["report"]["legalCheckFlags"] if f["rule"] == "PRODUCT_FACT_PENDING")
    assert "'아침 한 잔'" in told and "정하지 못함" in told and "'향긋한" not in told


def test_recheck_uses_the_same_condition(mkt, agent_http, rev, required):  # noqa: F811
    assert not recheck(mkt, agent_http, rev, text=PLAIN, after=bound(PLAIN))       # 분석 기록이 없다


def test_recheck_with_a_full_reading_can_be_published(mkt, agent_http, rev, required):  # noqa: F811
    assert recheck(mkt, agent_http, rev, text=PLAIN, after=WHOLE)


def test_an_unknown_verdict_is_refused(mkt, agent_http):
    review, run = new_review(mkt, text=PLAIN)
    r = complete(agent_http, run, review, report=report("SUITABLE"), verification={"states": ["VERIFIED"], "version": V},
                 claimRecords=read(PLAIN, (0, len(PLAIN), "SAFE")))
    assert r.status_code == 422
