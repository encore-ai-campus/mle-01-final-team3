"""보고서의 "법무 검토 필요" 표시: 받기·저장·응답. 판정과 법무 자동 전송 조건은 바꾸지 않는다."""

import pytest

from tests.helpers import API, complete, detail, new_review, report

FLAG = {"rule": "CODE_NOT_IN_CITED_LAW", "message": "위반 유형에 해당하지 않는 조항이 함께 인용되었습니다.", "evidenceIds": ["law:1"]}


def row(c, path: str) -> dict:
    return c.get(f"{API}{path}").json()["items"][0]


@pytest.mark.parametrize("extra, flags", [({}, []), ({"legalCheckFlags": []}, []), ({"legalCheckFlags": [FLAG]}, [FLAG])])
def test_flags_are_saved_and_shown(mkt, agent_http, extra, flags):
    rev, run = new_review(mkt)
    assert complete(agent_http, run, rev, report=report(**extra)).status_code == 200
    body = detail(mkt, rev)
    assert body["report"]["legalCheckFlags"] == flags
    assert body["report"]["decision"] == "UNSUITABLE"
    assert row(mkt, "/reviews")["needsLegalCheck"] is bool(flags)


def test_flagged_unsuitable_report_is_not_sent_to_legal(mkt, legal, agent_http):
    rev, run = new_review(mkt)
    complete(agent_http, run, rev, report=report(legalCheckFlags=[FLAG]))
    body = detail(mkt, rev)
    assert body["legal"] is None and body["allowedActions"] == ["RUN_RA", "CANCEL"]
    assert legal.get(f"{API}/legal-submissions").json()["items"] == []


def test_flagged_suitable_report_shows_flag_to_legal(mkt, legal, agent_http):
    rev, run = new_review(mkt)
    complete(agent_http, run, rev, report=report("SUITABLE", legalCheckFlags=[FLAG]))
    item = row(legal, "/legal-submissions")
    assert item["needsLegalCheck"] is True
    sub = legal.get(f"{API}/legal-submissions/{item['submissionId']}").json()
    assert sub["report"]["legalCheckFlags"] == [FLAG]
    assert row(mkt, "/reviews?view=SENT")["needsLegalCheck"] is True


def test_flag_needs_message(mkt, agent_http):
    rev, run = new_review(mkt)
    r = complete(agent_http, run, rev, report=report(legalCheckFlags=[{"rule": "X", "message": " "}]))
    assert r.status_code == 422
