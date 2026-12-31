"""제품 사실 확인은 그 문구·그 제품·그 근거에만 붙는다. 바뀌면 앞선 확인은 쓰지 않는다."""
import pytest

from tests.helpers import API, complete, detail, finish, new_review, report
from tests.test_review_flow import _send_to_legal_with_opinion
from tests.test_stable_contract import CLAIM, COPY, bound
from tests.test_suggestion_api import ask, ok, rev, suggested  # noqa: F401

V = "a" * 64
NOTE = "[확인 필요] 편집 초안입니다."


def recheck(mkt, agent_http, rev, *, text=None, state="VERIFIED", reason="편집", records=None, after=None, stored=None, **sent):
    """추천 하나를 받아 재심의까지 끝내고 법무 의견을 받는다. 게시할 수 있는지 돌려준다."""
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": COPY, "reason": reason}]),
                verification={"states": [state], "version": V}, claimRecords=records or bound(COPY, CLAIM)))
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs/{run}/recheck", json={"text": text} if text else {})
    assert r.status_code == 202, r.text
    check = r.json()["runId"]
    body = {"verification": {"states": ["VERIFIED"], "version": V}, "claimRecords": after or bound(text or COPY, CLAIM), **sent}
    ok(complete(agent_http, check, rev, report=report("SUITABLE", **({"reviewedText": stored} if stored else {})), **body))
    _send_to_legal_with_opinion(rev, check, mkt.user_id, "법무 검토 의견")
    return "PUBLISH" in detail(mkt, rev)["allowedActions"]


def item(mkt, rev):
    return detail(mkt, rev)["suggestionHistory"][-1]["suggestion"]["items"][0]


@pytest.mark.parametrize("records, state", [
    (bound(COPY, CLAIM), "VERIFIED"),
    (bound(COPY), "NO_CLAIM"),                                          # 찾은 주장이 없는 것은 확인이 아니다
    (bound(COPY, CLAIM, {"text": "문구", "evidence": []}), "DRAFT"),      # 근거 없는 주장이 하나라도 있다
    (bound("다른 문구", CLAIM), "DRAFT"),                                 # 확인한 문구가 저장할 문구와 다르다
    (None, "DRAFT")])                                                   # 근거 기록이 없다
def test_state_is_derived_from_the_evidence(mkt, agent_http, rev, records, state):  # noqa: F811
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": COPY, "reason": "편집"}]),
                verification={"states": ["VERIFIED"], "version": V}, **({"claimRecords": records} if records else {})))
    assert item(mkt, rev)["verification"] == state


@pytest.mark.parametrize("claim, version, state", [
    ({"span": [0, 2]}, V, "VERIFIED"),
    ({"span": [0, 4]}, V, "DRAFT"), ({"span": [3, 99]}, V, "DRAFT"), ({"span": [2, 0]}, V, "DRAFT"), ({"span": [0]}, V, "DRAFT"),
    ({"text": "다른 후보의 말"}, V, "DRAFT"),                        # 이 문구에 없는 말에 붙은 근거
    ({}, "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945", "DRAFT")])     # 조회한 사실이 없는데 근거가 있다
def test_evidence_must_belong_to_this_copy(mkt, agent_http, rev, claim, version, state):  # noqa: F811
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": COPY, "reason": "편집"}]),
                verification={"states": ["VERIFIED"], "version": version}, claimRecords=bound(COPY, {**CLAIM, **claim})))
    assert item(mkt, rev)["verification"] == state


def test_one_bad_record_holds_only_its_own_copy(mkt, agent_http, rev):  # noqa: F811
    """후보 셋 중 하나만 미확인이면 그 후보만 초안이고, 기록이 모자라면 남은 후보는 확인되지 않은 것이다."""
    texts = [COPY, "둘째 광고 문구", "셋째 광고 문구"]
    records = [bound(texts[0], CLAIM)[0], bound(texts[1], {**CLAIM, "evidence": []})[0]]
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": t, "reason": "편집"} for t in texts]),
                verification={"states": ["VERIFIED"] * 3, "version": V}, claimRecords=records))
    made = detail(mkt, rev)["suggestionHistory"][-1]["suggestion"]["items"]
    assert [x["verification"] for x in made] == ["VERIFIED", "DRAFT", "DRAFT"]


def test_swapped_records_confirm_nothing(mkt, agent_http, rev):  # noqa: F811
    texts = [COPY, "둘째 광고 문구"]
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": t, "reason": "편집"} for t in texts]),
                verification={"states": ["VERIFIED"] * 2, "version": V},
                claimRecords=[bound(texts[1], CLAIM)[0], bound(texts[0], CLAIM)[0]]))
    made = detail(mkt, rev)["suggestionHistory"][-1]["suggestion"]["items"]
    assert [x["verification"] for x in made] == ["DRAFT", "DRAFT"]


def test_a_broken_recheck_record_blocks_publishing(mkt, agent_http, rev):  # noqa: F811
    assert not recheck(mkt, agent_http, rev, after=bound(COPY, {**CLAIM, "span": [1, 3]}))


def test_agent_draft_is_never_raised(mkt, agent_http, rev):  # noqa: F811
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": COPY, "reason": "편집"}]),
                verification={"states": ["DRAFT"], "version": V}, claimRecords=bound(COPY, CLAIM)))
    assert item(mkt, rev)["verification"] == "DRAFT"


def test_bound_copy_can_be_published(mkt, agent_http, rev):  # noqa: F811
    assert recheck(mkt, agent_http, rev)


@pytest.mark.parametrize("change", [
    dict(after=bound("다른 문구", CLAIM)),                    # 재심의가 확인한 문구가 다르다
    dict(claimRecords=None),                                # 재심의가 근거를 보내지 않았다
    dict(stored="Agent가 바꿔 저장한 문구"),                   # 저장된 문구가 확인한 문구와 다르다
    dict(verification={"states": ["VERIFIED"], "version": "b" * 64}),   # 근거 자료가 바뀌었다
    dict(state="DRAFT"), dict(reason=NOTE),                  # 초안을 그대로 골랐다
    dict(text="직접 고친 문구", after=bound(COPY, CLAIM))])      # 고친 문구에 고치기 전 확인을 붙였다
def test_a_changed_copy_or_evidence_blocks_publishing(mkt, agent_http, rev, change):  # noqa: F811
    assert not recheck(mkt, agent_http, rev, **change)


def test_edited_draft_is_judged_on_its_own(mkt, agent_http, rev):  # noqa: F811
    """초안의 미확인 주장을 지운 문구는 새로 확인되면 게시할 수 있고, 앞선 확인을 물려받지 않는다."""
    edited = "직접 고친 문구"
    assert recheck(mkt, agent_http, rev, state="DRAFT", text=edited, after=bound(edited, {**CLAIM, "text": "문구"}))
    review = detail(mkt, rev)
    assert review["report"]["reviewedText"] == "직접 고친 문구"


def test_changed_product_info_voids_the_report(mkt, agent_http, rev):  # noqa: F811
    assert recheck(mkt, agent_http, rev)
    run = ask(mkt, rev, additionalProductInfo={"ORIGIN_MANUFACTURING": "중국산"})
    ok(complete(agent_http, run, rev, suggestion={"outcome": "SUGGESTION_UNSAFE", "reason": "통과한 문구가 없습니다.",
                                                  "excluded": [{"reason": "원산지"}]}))
    assert "PUBLISH" not in detail(mkt, rev)["allowedActions"] and "RUN_RA" in detail(mkt, rev)["allowedActions"]
    r = mkt.post(f"{API}/reviews/{rev}/close", json={"closeType": "PUBLISHED", "publishedText": COPY})
    assert r.status_code == 409


def test_same_product_info_keeps_the_report(mkt, agent_http, rev):  # noqa: F811
    assert recheck(mkt, agent_http, rev)
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion={"outcome": "SUGGESTION_UNSAFE", "reason": "통과한 문구가 없습니다.",
                                                  "excluded": [{"reason": "표현"}]}))
    assert "PUBLISH" in detail(mkt, rev)["allowedActions"]


def test_a_copy_belongs_to_its_own_review(mkt, agent_http, rev):  # noqa: F811
    """다른 건에서 확인한 추천을 이 건의 재심의에 쓸 수 없다."""
    run = ask(mkt, rev)
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": COPY, "reason": "편집"}]),
                verification={"states": ["VERIFIED"], "version": V}, claimRecords=bound(COPY, CLAIM)))
    other, first = new_review(mkt, title="다른 제품")
    finish(agent_http, first, other)
    assert mkt.post(f"{API}/reviews/{other}/ra-runs/{run}/recheck", json={}).status_code == 404
