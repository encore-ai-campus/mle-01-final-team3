"""버전 이력: 검토함에서 이전 버전 펼치기(VH-2·13), 보고서 나란히 보기(VH-6·15), 이전 버전 보고서(VH-10·18)."""

from sqlalchemy import event, select

from app.core.db import SessionLocal, engine
from app.models import LegalSubmission
from tests.helpers import API, finish, new_review, suggest


def submission_of(run_id: str) -> str:
    with SessionLocal() as s:
        return s.scalars(select(LegalSubmission.id).where(LegalSubmission.report_run_id == run_id)).one()


def recheck(mkt, agent_http, rid: str, decision: str) -> str:
    """추천 → 재심의 완료까지. 새 보고서의 runId."""
    run_id = mkt.post(f"{API}/reviews/{rid}/ra-runs/{suggest(mkt, agent_http, rid)}/recheck").json()["runId"]
    finish(agent_http, run_id, rid, decision)
    return run_id


def three_versions(mkt, legal, agent_http):
    """v1 부적합 → v2 적합·법무 의견 → v3 적합(검토 대기)."""
    rid, first_run = new_review(mkt)
    finish(agent_http, first_run, rid, "UNSUITABLE")
    v2 = submission_of(recheck(mkt, agent_http, rid, "SUITABLE"))
    legal.post(f"{API}/legal-submissions/{v2}/start")
    assert legal.post(f"{API}/legal-submissions/{v2}/opinion", json={"reason": "표현을 바꿔 주세요."}).status_code == 200
    v3 = submission_of(recheck(mkt, agent_http, rid, "SUITABLE"))
    return rid, v2, v3


def test_marketing_gets_every_version_with_legal_opinion(mkt, mkt_b, legal, agent_http):
    rid, v2, v3 = three_versions(mkt, legal, agent_http)
    body = mkt_b.get(f"{API}/reviews/{rid}/versions").json()  # 팀 공유: 다른 작성자도 본다
    assert body["reviewId"] == rid and body["latestVersion"] == 3
    assert body["title"] and body["productCategory"] == "GENERAL_FOOD" and body["author"]["userId"] == mkt.user_id
    assert [(i["version"], i["decision"]) for i in body["items"]] == [(3, "SUITABLE"), (2, "SUITABLE"), (1, "UNSUITABLE")]
    newest, second, first = body["items"]
    assert (newest["legal"]["submissionId"], newest["legal"]["legalStatus"]) == (v3, "PENDING")
    assert second["legal"]["submissionId"] == v2 and second["legal"]["reason"] == "표현을 바꿔 주세요."
    assert second["legal"]["reviewer"]["userId"] == legal.user_id
    assert first["legal"] is None
    assert first["findings"] and first["reviewedText"] and first["createdAt"].endswith("+09:00")


def test_legal_gets_versions_up_to_the_submitted_report(mkt, legal, agent_http):
    rid, v2, v3 = three_versions(mkt, legal, agent_http)
    body = legal.get(f"{API}/legal-submissions/{v3}/versions").json()
    assert [i["version"] for i in body["items"]] == [3, 2, 1]
    old = legal.get(f"{API}/legal-submissions/{v2}/versions").json()
    assert [i["version"] for i in old["items"]] == [2, 1] and old["latestVersion"] == 3
    # 펼쳐 봐도 검토가 시작되지 않는다
    assert legal.get(f"{API}/legal-submissions/{v3}").json()["legalStatus"] == "PENDING"
    items = legal.get(f"{API}/legal-submissions").json()["items"]
    assert {i["submissionId"]: i["version"] for i in items} == {v3: 3, v2: 2}


def test_versions_read_in_one_query_after_login_check(mkt, legal, agent_http):
    """DB가 멀면 쿼리 수가 곧 기다리는 시간이다: 로그인 확인 1번 + 이력 1번."""
    rid, _, v3 = three_versions(mkt, legal, agent_http)
    queries = []

    def count(conn, cursor, statement, *_):
        queries.append(statement)

    for client, path in ((mkt, f"reviews/{rid}"), (legal, f"legal-submissions/{v3}")):
        queries.clear()
        event.listen(engine, "before_cursor_execute", count)
        try:
            assert client.get(f"{API}/{path}/versions").status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", count)
        assert len(queries) == 2


def test_versions_permissions_and_missing(mkt, legal, agent_http):
    rid, run_id = new_review(mkt)
    assert mkt.get(f"{API}/reviews/{rid}/versions").json()["items"] == []  # 보고서 전
    finish(agent_http, run_id, rid, "SUITABLE")
    sid = submission_of(run_id)
    assert legal.get(f"{API}/reviews/{rid}/versions").status_code == 403
    assert mkt.get(f"{API}/legal-submissions/{sid}/versions").status_code == 403
    assert mkt.get(f"{API}/reviews/none/versions").status_code == 404
    assert legal.get(f"{API}/legal-submissions/none/versions").status_code == 404


def test_pdf_of_an_old_version(mkt, legal, agent_http):
    rid, v2, v3 = three_versions(mkt, legal, agent_http)
    for client, path in ((mkt, f"reviews/{rid}"), (legal, f"legal-submissions/{v3}")):
        r = client.get(f"{API}/{path}/report.pdf", params={"version": 1})
        assert r.status_code == 200 and "v1.pdf" in r.headers["content-disposition"]
        assert client.get(f"{API}/{path}/report.pdf", params={"version": 9}).status_code == 404
    # 요청받은 버전보다 새 보고서는 법무가 받을 수 없다
    assert legal.get(f"{API}/legal-submissions/{v2}/report.pdf", params={"version": 3}).status_code == 404
