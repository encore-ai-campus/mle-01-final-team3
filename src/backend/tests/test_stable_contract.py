import pytest
from tests.helpers import API, complete, detail, report
from tests.test_suggestion_api import ask, rev, suggested, ok
from tests.test_review_flow import _send_to_legal_with_opinion
from app.core.config import settings
from app.reviews.facts import text_hash

COPY = "광고 문구"


@pytest.fixture(autouse=True)
def required(monkeypatch):
    """게시 필수 검증(PUBLISH_FACT_CHECK=required)을 켰을 때의 계약이다. 끈 상태(기본값)는 test_publish_gate가 본다."""
    monkeypatch.setattr(settings, "publish_fact_check", "required")


CLAIM = {"text": "광고", "kind": "문장", "evidence": ["chunk-1@v1"]}


def bound(text=COPY, *claims):
    return [{"textHash": text_hash(text), "claims": list(claims)}]


def read_whole(text=COPY):
    """문구 전체를 읽었고 주장이 없다는 기록. 필수 검증에서는 이 기록이 있어야 게시할 수 있다."""
    return [{**bound(text)[0], "analysis": {"version": "clause-1", "clauses": [
        {"span": [0, len(text)], "verdict": "NOT_A_CLAIM", "reason": "감각·느낌"}]}}]


@pytest.mark.parametrize("state,version,expected", [
    ("DRAFT","a",409), ("VERIFIED","b",409), ("VERIFIED","a",200), ("VERIFIED",None,409)])
def test_publication_after_legal(mkt, agent_http, rev, state, version, expected):
    run = ask(mkt,rev)
    ok(complete(agent_http,run,rev,suggestion=suggested([{"text":"광고 문구","reason":"편집"}]),
                verification={"states":[state],"version":"a"*64}, claimRecords=read_whole()))
    r=mkt.post(f"{API}/reviews/{rev}/ra-runs/{run}/recheck",json={})
    assert r.status_code==202,r.text
    check=r.json()["runId"]
    proof={"states":["VERIFIED"],"version":version*64} if version else None
    ok(complete(agent_http,check,rev,report=report("SUITABLE"),verification=proof,claimRecords=read_whole()))
    _send_to_legal_with_opinion(rev,check,mkt.user_id,"법무 검토 의견")
    assert ("PUBLISH" in detail(mkt,rev)["allowedActions"]) == (expected==200)
    r=mkt.post(f"{API}/reviews/{rev}/close",json={"closeType":"PUBLISHED","publishedText":COPY})
    assert r.status_code==expected,r.text
    if expected==409:
        assert not detail(mkt,rev).get("closedAt")


@pytest.mark.parametrize("decision,flags,note,publish", [
    ("SUITABLE", [], None, True), ("UNSUITABLE", [], None, False), ("INCONCLUSIVE", [], None, False),
    ("SUITABLE", [{"rule": "PRODUCT_FACT_PENDING"}], None, False), ("SUITABLE", [], "[확인 필요] 근거", False)])
def test_publish_needs_decision_fact_and_legal(decision, flags, note, publish):
    """법무 의견, 판정, 제품 사실은 서로를 대신하지 않는다."""
    from types import SimpleNamespace as N
    from app.reviews import codes as C
    from app.reviews.state import _report_actions

    report = N(run_id="r", decision=decision, legal_check_flags=flags, improvement_note=note, reviewed_text=COPY)
    check = {"state": "VERIFIED", "version": "a" * 64, "textHash": text_hash(COPY)}
    assert (C.PUBLISH in _report_actions(report, N(report_run_id="r", status=C.OPINION_SENT), check)) is publish
    assert C.PUBLISH not in _report_actions(report, None, check)
