"""정상 흐름: 검토 요청 → Agent 작업 요청 → 완료 통지 → 보고서 조회, AI 추천 요청 → 재심의 → 버전 +1."""

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.security import utcnow
from app.models import ActivityLog, LegalSubmission, Notification, Report, ReviewRun
from tests.helpers import API, SUGGESTION, complete, detail, fail, finish, new_review, report, run_of, suggest


def test_create_review_returns_202_and_dispatches_job(mkt, agent):
    r = mkt.post(f"{API}/reviews", json={"title": "면역력 음료", "productCategory": "GENERAL_FOOD", "channel": "SNS",
                                          "mainIngredients": ["홍삼", "비타민C"], "text": "면역력 쑥쑥"})  # fmt: skip
    assert r.status_code == 202
    body = r.json()
    assert body["stage"] == "AI_SCREENING" and body["runStatus"] == "QUEUED"
    assert r.headers["Location"] == f"{API}/review-runs/{body['runId']}"

    # 응답 뒤 Agent에 작업 요청 1번 → 202 → RUNNING
    job = agent.last()
    assert job == {
        "schemaVersion": "1.0", "runId": body["runId"], "reviewId": body["reviewId"], "stage": "AI_SCREENING",
        "title": "면역력 음료", "productCategory": "GENERAL_FOOD", "channel": "SNS", "mainIngredients": ["홍삼", "비타민C"],
        "recognitionNo": None, "netWeight": None, "shelfLife": None, "text": "면역력 쑥쑥", "attachments": [],
        "baseReportRunId": None, "baseReport": None, "initialReport": None, "legalOpinion": None,
    }  # fmt: skip
    run = run_of(mkt, body["runId"])
    assert run["runStatus"] == "RUNNING" and run["attempt"] == 1
    assert run["startedAt"] and run["finishedAt"] is None and run["error"] is None
    assert run["updatedAt"].endswith("+09:00")

    d = detail(mkt, body["reviewId"])
    assert d["runStatus"] == "RUNNING" and d["latestRunId"] == body["runId"]
    assert d["report"] is None and d["allowedActions"] == []  # 실행 중 버튼 잠금


def test_blank_fields_are_422(mkt):
    r = mkt.post(f"{API}/reviews", json={"title": " ", "productCategory": "GENERAL_FOOD"})
    assert r.status_code == 422
    fields = {(e["field"], e["code"]) for e in r.json()["error"]["fieldErrors"]}
    assert fields == {("title", "REQUIRED"), ("text", "REQUIRED"), ("channel", "REQUIRED")}


def test_channel_and_ingredients_rules(mkt):
    body = {"title": "t", "productCategory": "GENERAL_FOOD", "text": "x"}
    r = mkt.post(f"{API}/reviews", json={**body, "channel": "TV"})  # DETAIL_PAGE·SNS·BANNER만
    assert r.status_code == 422 and r.json()["error"]["fieldErrors"][0]["field"] == "channel"
    r = mkt.post(f"{API}/reviews", json={**body, "channel": "SNS", "mainIngredients": ["홍삼", " "]})
    assert r.status_code == 422 and r.json()["error"]["fieldErrors"][0]["field"] == "mainIngredients[1]"
    # 주요 원료는 생략하면 빈 배열
    rid = mkt.post(f"{API}/reviews", json={**body, "channel": "SNS"}).json()["reviewId"]
    d = detail(mkt, rid)
    assert d["channel"] == "SNS" and d["mainIngredients"] == []


def test_recognition_no_is_normalized_stored_and_sent_to_agent(mkt, agent):
    body = {"title": "t", "productCategory": "HEALTH_FUNCTIONAL_FOOD", "channel": "DETAIL_PAGE", "text": "x"}
    # 개별인정형 자료의 여러 표기를 받아 YYYY-N으로 바꾼다
    for raw, expected in [("제2023-40호", "2023-40"), ("New제2007-13호", "2007-13"),
                          ("기능성원료인정제2021-05호", "2021-5"), (" 2023-40 ", "2023-40")]:  # fmt: skip
        r = mkt.post(f"{API}/reviews", json={**body, "recognitionNo": raw})
        assert r.status_code == 202, (raw, r.text)
        assert agent.last()["recognitionNo"] == expected
        assert detail(mkt, r.json()["reviewId"])["recognitionNo"] == expected
    # 생략하면 null
    rid = mkt.post(f"{API}/reviews", json=body).json()["reviewId"]
    assert agent.last()["recognitionNo"] is None and detail(mkt, rid)["recognitionNo"] is None


def test_recognition_no_rules(mkt):
    hff = {"title": "t", "productCategory": "HEALTH_FUNCTIONAL_FOOD", "channel": "DETAIL_PAGE", "text": "x"}
    for bad in ["2023", "제2023호", "23-40", "2023-40-1", "abc", " "]:
        r = mkt.post(f"{API}/reviews", json={**hff, "recognitionNo": bad})
        assert r.status_code == 422, bad
        assert r.json()["error"]["fieldErrors"] == [{"field": "recognitionNo", "code": "INVALID"}]
    # 건강기능식품이 아니면 인정번호를 받지 않는다
    for category in ["GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"]:
        r = mkt.post(f"{API}/reviews", json={**hff, "productCategory": category, "recognitionNo": "2023-40"})
        assert r.status_code == 422
        assert r.json()["error"]["fieldErrors"] == [{"field": "recognitionNo", "code": "INVALID"}]
    # 제품군 자체가 틀리면 제품군 오류만
    r = mkt.post(f"{API}/reviews", json={**hff, "productCategory": "DRUG", "recognitionNo": "2023-40"})
    assert [e["field"] for e in r.json()["error"]["fieldErrors"]] == ["productCategory"]


def test_net_weight_and_shelf_life_are_stored_and_sent_to_agent(mkt, agent, agent_http):
    facts = {"netWeight": "400g", "shelfLife": "제조일로부터 6개월"}
    rev, run = new_review(mkt, **facts)
    assert {k: agent.last()[k] for k in facts} == facts  # 최초 심의
    d = detail(mkt, rev)
    assert d["netWeight"] == "400g" and d["shelfLife"] == "제조일로부터 6개월"

    # 추천·재심의에도 같은 값을 보낸다
    finish(agent_http, run, rev, "UNSUITABLE")
    sug_run = suggest(mkt, agent_http, rev)
    assert agent.last()["stage"] == "RA_SUGGEST" and {k: agent.last()[k] for k in facts} == facts
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck").status_code == 202
    assert agent.last()["stage"] == "RA_RECHECK" and {k: agent.last()[k] for k in facts} == facts

    # 생략하면 null
    rid, _ = new_review(mkt)
    assert agent.last()["netWeight"] is None and agent.last()["shelfLife"] is None
    d = detail(mkt, rid)
    assert d["netWeight"] is None and d["shelfLife"] is None


def test_net_weight_and_shelf_life_rules(mkt):
    body = {"title": "t", "productCategory": "GENERAL_FOOD", "channel": "SNS", "text": "x"}
    for field in ["netWeight", "shelfLife"]:
        for bad in ["", " ", "가" * 101]:  # 빈 문자열 대신 null, 100자까지
            r = mkt.post(f"{API}/reviews", json={**body, field: bad})
            assert r.status_code == 422, (field, bad)
            assert r.json()["error"]["fieldErrors"] == [{"field": field, "code": "INVALID"}]
        assert mkt.post(f"{API}/reviews", json={**body, field: "가" * 100}).status_code == 202
        assert mkt.post(f"{API}/reviews", json={**body, field: None}).status_code == 202


def test_title_over_200_is_422(mkt):
    body = {"productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "text": "문구"}
    r = mkt.post(f"{API}/reviews", json={**body, "title": "가" * 201})
    assert r.status_code == 422
    assert [(e["field"], e["code"]) for e in r.json()["error"]["fieldErrors"]] == [("title", "INVALID")]
    assert mkt.post(f"{API}/reviews", json={**body, "title": "가" * 200}).status_code == 202


def test_only_marketing_can_request(legal):
    r = legal.post(f"{API}/reviews", json={"title": "a", "productCategory": "GENERAL_FOOD", "text": "b"})
    assert r.status_code == 403


def test_unsuitable_report_v1(mkt, agent_http):
    rev, run = new_review(mkt)
    res = finish(agent_http, run, rev, "UNSUITABLE")
    assert res["runStatus"] == "SUCCEEDED" and res["finishedAt"]

    d = detail(mkt, rev)
    assert d["runStatus"] == "SUCCEEDED"
    rep = d["report"]
    assert rep["runId"] == run and rep["stage"] == "AI_SCREENING" and rep["version"] == 1
    assert rep["reviewedText"] == d["text"]  # AI 심의는 원문
    assert rep["decision"] == "UNSUITABLE" and rep["findings"][0]["violationCode"] == "3"
    assert rep["findings"][0]["sources"][0]["reference"] == "제8조 제1항"
    assert d["previousReport"] is None and d["suggestion"] is None and d["legal"] is None
    assert d["allowedActions"] == ["RUN_RA", "CANCEL"]


def test_report_keeps_the_agent_review_copy(mkt, agent, agent_http):
    rev, run = new_review(mkt)
    copy = "국산 콩으로 만든 두부입니다."
    assert complete(agent_http, run, rev, report=report("UNSUITABLE", reviewedText=copy)).status_code == 200
    d = detail(mkt, rev)
    assert d["report"]["reviewedText"] == copy
    assert d["text"] != copy
    suggest(mkt, agent_http, rev)
    assert agent.jobs[-1]["baseReport"]["reviewedText"] == copy


def test_suitable_report_goes_to_legal_review(mkt, agent_http):
    """적합이면 법무 검토로 자동 전환: 마케팅이 고를 버튼 없이 바로 법무 검토 대기."""
    rev, run = new_review(mkt)
    finish(agent_http, run, rev, "SUITABLE")
    d = detail(mkt, rev)
    assert d["legal"]["legalStatus"] == "PENDING" and d["legal"]["submissionId"]
    assert d["allowedActions"] == []


def test_report_view_logs_activity_every_time(mkt, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev)
    detail(mkt, rev)
    detail(mkt, rev)
    with SessionLocal() as db:
        ops = db.scalars(select(ActivityLog.operation).where(ActivityLog.user_id == mkt.user_id)).all()
    assert ops.count("REPORT_VIEWED") == 2 and ops.count("REVIEW_REQUESTED") == 1


def test_other_marketer_sees_report_without_actions(mkt, mkt_b, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev)
    assert detail(mkt_b, rev)["allowedActions"] == []
    r = mkt_b.post(f"{API}/reviews/{rev}/ra-runs")
    assert r.status_code == 403


def test_unknown_review_404(mkt):
    r = mkt.get(f"{API}/reviews/revw_none")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


def test_ra_suggest_then_recheck_bumps_version(mkt, agent, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev, "UNSUITABLE")

    # [AI 추천 요청] → RA_SUGGEST: 직전 보고서를 함께 보낸다
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs")
    assert r.status_code == 202 and r.json()["stage"] == "RA_SUGGEST"
    sug_run = r.json()["runId"]
    job = agent.last()
    assert job["stage"] == "RA_SUGGEST" and job["baseReportRunId"] == run
    assert job["baseReport"]["version"] == 1 and job["legalOpinion"] is None
    assert job["initialReport"] is None  # 최신이 v1이면 보내지 않는다
    assert detail(mkt, rev)["allowedActions"] == []  # 실행 중
    assert detail(mkt, rev)["reviewingText"] == detail(mkt, rev)["text"]  # 추천 생성은 원문 기준

    # 추천 문구 도착 → 보고서는 그대로(v1), 확인 팝업 버튼만
    assert complete(agent_http, sug_run, rev, suggestion=SUGGESTION).status_code == 200
    d = detail(mkt, rev)
    assert d["report"]["version"] == 1 and d["report"]["runId"] == run
    assert d["suggestion"]["runId"] == sug_run and d["suggestion"]["text"] == SUGGESTION["text"]
    assert d["suggestion"]["rationale"] == SUGGESTION["rationale"] and d["suggestion"]["createdAt"]
    assert d["allowedActions"] == ["RECHECK_SUGGESTION", "DISMISS_SUGGESTION"]

    # [재작성] → RA_RECHECK: 문구 자리에 추천 문구
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck")
    assert r.status_code == 202 and r.json()["stage"] == "RA_RECHECK"
    recheck_run = r.json()["runId"]
    assert agent.last()["text"] == SUGGESTION["text"] and agent.last()["baseReportRunId"] == run
    d = detail(mkt, rev)
    assert d["suggestion"] is None
    assert d["reviewingText"] == SUGGESTION["text"] and d["text"] != SUGGESTION["text"]  # 새 보고서 전에도 심의 중인 문구

    # 재심의 적합 → v2, reviewedText = 추천 문구, 이전 문구 = v1
    rep = report("SUITABLE")
    rep["findings"][0]["text"] = SUGGESTION["text"]
    assert complete(agent_http, recheck_run, rev, report=rep).status_code == 200
    d = detail(mkt, rev)
    assert d["report"]["version"] == 2 and d["report"]["stage"] == "RA_RECHECK"
    assert d["report"]["reviewedText"] == SUGGESTION["text"]
    assert d["previousReport"]["version"] == 1
    assert d["previousReport"]["decision"] == "UNSUITABLE"
    assert d["previousReport"]["reviewedText"] == d["text"]
    assert d["previousReport"]["runId"] == run
    assert d["previousReport"]["findings"]
    assert d["legal"]["legalStatus"] == "PENDING" and d["allowedActions"] == []  # 재심의 적합도 법무 검토로 자동 전환

    with SessionLocal() as db:
        types = db.scalars(select(Notification.type).where(Notification.user_id == mkt.user_id)).all()
    assert sorted(types) == ["RA_COMPLETED", "RA_SUGGESTED"]


def test_suggest_after_recheck_sends_initial_report(mkt, agent, agent_http):
    """재심의 뒤(v2 이상) 다시 AI 추천을 요청하면 최초 AI 심의 보고서(v1)를 initialReport로 함께 보낸다."""
    rev, run = new_review(mkt)
    finish(agent_http, run, rev, "UNSUITABLE")  # v1
    sug_run = suggest(mkt, agent_http, rev)
    recheck_run = mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck").json()["runId"]
    assert agent.last()["initialReport"] is None  # 재심의 작업 요청에는 보내지 않는다
    finish(agent_http, recheck_run, rev, "UNSUITABLE")  # v2도 부적합

    assert mkt.post(f"{API}/reviews/{rev}/ra-runs").status_code == 202
    job = agent.last()
    assert job["stage"] == "RA_SUGGEST" and job["baseReportRunId"] == recheck_run
    assert job["baseReport"]["version"] == 2 and job["baseReport"]["reviewedText"] == SUGGESTION["text"]
    initial = job["initialReport"]
    assert initial["version"] == 1 and initial["runId"] == run and initial["stage"] == "AI_SCREENING"
    assert initial["reviewedText"] == detail(mkt, rev)["text"] and initial["decision"] == "UNSUITABLE"
    assert set(initial) == set(job["baseReport"])  # baseReport와 같은 형식

    # 3차 판정은 검토함의 단일 최신 행이 되고 상세는 2차 보고서와 연결된다.
    second_suggestion_run = mkt.get(f"{API}/reviews/{rev}").json()["latestRunId"]
    assert complete(agent_http, second_suggestion_run, rev, suggestion=SUGGESTION).status_code == 200
    third_run = mkt.post(f"{API}/reviews/{rev}/ra-runs/{second_suggestion_run}/recheck").json()["runId"]
    finish(agent_http, third_run, rev, "SUITABLE")
    latest = detail(mkt, rev)
    assert latest["report"]["version"] == 3 and latest["report"]["runId"] == third_run
    assert latest["previousReport"]["version"] == 2
    assert latest["previousReport"]["runId"] == recheck_run
    assert latest["previousReport"]["summary"]
    assert latest["legal"]["legalStatus"] == "PENDING"
    rows = mkt.get(f"{API}/reviews", params={"view": "ALL"}).json()["items"]
    linked = [row for row in rows if row["reviewId"] == rev]
    assert len(linked) == 1
    assert linked[0]["version"] == 3 and linked[0]["reportRunId"] == third_run


EDITED = "여주를 원료로 만든 여주즙, 하루 한 포"


def _ready_suggestion(mkt, agent_http) -> tuple[str, str]:
    rev, run = new_review(mkt)
    finish(agent_http, run, rev, "UNSUITABLE")
    return rev, suggest(mkt, agent_http, rev)


def test_recheck_with_edited_text_reviews_that_text(mkt, agent, agent_http):
    """직접 수정한 문구로 심의하고, 실패 후 재시도와 새 보고서에도 그 문구를 쓴다. AI 추천 원문은 남긴다."""
    rev, sug_run = _ready_suggestion(mkt, agent_http)
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck", json={"text": f"  {EDITED}\n"})
    assert r.status_code == 202 and r.json()["stage"] == "RA_RECHECK"
    recheck_run = r.json()["runId"]
    assert agent.last()["text"] == EDITED

    with SessionLocal() as db:
        assert db.get(ReviewRun, recheck_run).input_text == EDITED
        assert db.get(ReviewRun, sug_run).suggestion["items"][0]["text"] == SUGGESTION["text"]
        assert db.get(ReviewRun, sug_run).suggestion["status"] == "RECHECKED"

    fail(agent_http, recheck_run, rev)
    retry_run = mkt.post(f"{API}/review-runs/{recheck_run}/retry").json()["runId"]
    assert agent.last()["text"] == EDITED
    finish(agent_http, retry_run, rev, "SUITABLE")
    d = detail(mkt, rev)
    assert d["report"]["version"] == 2 and d["report"]["reviewedText"] == EDITED
    assert d["previousReport"]["reviewedText"] == d["text"]


@pytest.mark.parametrize("body", [{}, {"text": None}])
def test_recheck_without_edited_text_uses_suggestion(mkt, agent, agent_http, body):
    rev, sug_run = _ready_suggestion(mkt, agent_http)
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck", json=body).status_code == 202
    assert agent.last()["text"] == SUGGESTION["text"]


@pytest.mark.parametrize("text", ["", "  \n ", "가" * 2001])
def test_recheck_rejects_blank_or_too_long_text(mkt, agent_http, text):
    """잘못된 문구는 422이고, 추천 문구는 확인 대기로 남아 고쳐서 다시 보낼 수 있다."""
    rev, sug_run = _ready_suggestion(mkt, agent_http)
    url = f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck"
    r = mkt.post(url, json={"text": text})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert detail(mkt, rev)["allowedActions"] == ["RECHECK_SUGGESTION", "DISMISS_SUGGESTION"]
    assert mkt.post(url, json={"text": "가" * 2000}).status_code == 202


def test_recheck_edited_text_is_author_only(mkt, mkt_b, agent_http):
    rev, sug_run = _ready_suggestion(mkt, agent_http)
    r = mkt_b.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck", json={"text": EDITED})
    assert r.status_code == 403
    assert detail(mkt, rev)["suggestion"]["text"] == SUGGESTION["text"]


def test_recheck_edited_text_idempotency(mkt, agent_http):
    rev, sug_run = _ready_suggestion(mkt, agent_http)
    url, headers = f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck", {"Idempotency-Key": f"edit-{sug_run}"}
    first = mkt.post(url, json={"text": EDITED}, headers=headers)
    again = mkt.post(url, json={"text": EDITED}, headers=headers)
    assert first.status_code == again.status_code == 202 and first.json()["runId"] == again.json()["runId"]
    assert mkt.post(url, json={"text": "다른 문구"}, headers=headers).status_code == 409


def test_recheck_twice_is_409(mkt, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev)
    sug_run = suggest(mkt, agent_http, rev)
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck").status_code == 202
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck")
    assert r.status_code == 409 and r.json()["error"]["code"] == "STATE_CONFLICT"


def test_dismiss_restores_previous_actions(mkt, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev)
    sug_run = suggest(mkt, agent_http, rev)
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/dismiss")
    assert r.status_code == 200
    d = r.json()
    assert d["suggestion"] is None and d["report"]["version"] == 1
    assert d["allowedActions"] == ["RUN_RA", "CANCEL"]
    # 이미 [닫기]한 문구
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/dismiss").status_code == 409
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck").status_code == 409
    # 다시 AI 추천 요청 가능 (횟수 제한 없음)
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs").status_code == 202


def test_suggestion_of_other_review_is_404(mkt, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev)
    sug_run = suggest(mkt, agent_http, rev)
    other, other_run = new_review(mkt, "다른 광고")
    assert mkt.post(f"{API}/reviews/{other}/ra-runs/{sug_run}/dismiss").status_code == 404


def test_ra_run_not_allowed_when_suitable(mkt, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev, "SUITABLE")
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs")
    assert r.status_code == 409 and r.json()["error"]["code"] == "STATE_CONFLICT"


def test_ra_run_not_allowed_while_running(mkt):
    rev, _ = new_review(mkt)
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs").status_code == 409


def _send_to_legal_with_opinion(review_id: str, report_run_id: str, author_id: str, reason: str) -> None:
    """법무 흐름은 다른 담당 범위라 DB를 직접 바꾼다. 적합 보고서로 자동 생긴 법무 요청에 검토 의견을 채운다."""
    with SessionLocal() as db:
        now = utcnow()
        sub = db.scalars(select(LegalSubmission).where(LegalSubmission.report_run_id == report_run_id)).one()
        assert sub.review_id == review_id and sub.sender_id == author_id
        sub.status, sub.reason, sub.decided_at = "OPINION_SENT", reason, now
        db.commit()


def test_legal_opinion_actions_and_suggest_payload(mkt, agent, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev, "SUITABLE")
    _send_to_legal_with_opinion(rev, run, mkt.user_id, "‘면역력’ 표현은 근거가 필요합니다.")
    d = detail(mkt, rev)
    assert d["legal"]["legalStatus"] == "OPINION_SENT" and d["legal"]["reason"].startswith("‘면역력’")
    assert d["allowedActions"] == ["PUBLISH", "RUN_RA", "CANCEL"]

    assert mkt.post(f"{API}/reviews/{rev}/ra-runs").status_code == 202
    assert agent.last()["legalOpinion"] == "‘면역력’ 표현은 근거가 필요합니다."


def test_idempotency_key_returns_same_run(mkt, agent):
    body = {"title": "중복 클릭 광고", "productCategory": "GENERAL_FOOD", "channel": "BANNER", "text": "문구"}
    h = {"Idempotency-Key": "k-1"}
    a = mkt.post(f"{API}/reviews", json=body, headers=h)
    b = mkt.post(f"{API}/reviews", json=body, headers=h)
    assert a.status_code == b.status_code == 202
    assert a.json() == b.json() and b.headers["Location"] == a.headers["Location"]
    assert len(agent.jobs) == 1  # 작업 요청도 한 번만
    c = mkt.post(f"{API}/reviews", json={**body, "text": "다른 문구"}, headers=h)
    assert c.status_code == 409


def test_report_is_stored_once_per_run(mkt, agent_http):
    rev, run = new_review(mkt)
    finish(agent_http, run, rev)
    with SessionLocal() as db:
        assert len(db.scalars(select(Report).where(Report.review_id == rev)).all()) == 1
