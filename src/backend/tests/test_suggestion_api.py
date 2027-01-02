"""AI 추천 문구 창 API: 요청 항목, 추천 결과 종류, 이어서 추천, 추가 제품 정보 저장."""

from datetime import timedelta

import pytest

from app.core.db import SessionLocal
from app.core.security import utcnow
from app.models import Review, ReviewRun
from tests.helpers import API, INPUT_ERROR, INTERNAL, SUGGESTION, complete, detail, fail, finish, new_review, suggest

ITEMS = [{"text": f"추천 문구 {i}", "reason": f"수정 이유 {i}"} for i in (1, 2, 3)]
NEEDED = [{"code": "MAIN_INGREDIENT", "label": "원재료", "reason": "원재료 정보가 필요합니다."}]


def suggested(items=ITEMS, **kw) -> dict:
    return {"outcome": "SUGGESTED", "reason": "위반 표현을 뺐습니다.", "items": items, "neededInfo": [], "excluded": [], **kw}


NEEDS_INFO = {"outcome": "NEEDS_INFO", "reason": "제품 정보가 부족합니다.", "neededInfo": NEEDED, "items": [], "excluded": []}
UNSAFE = {"outcome": "SUGGESTION_UNSAFE", "reason": "통과한 문구가 없습니다.", "excluded": [{"reason": "효능 표현"}]}
REJECTED = {"type": "REJECTED", "reason": "PRIVACY", "message": "개인정보가 포함된 입력은 처리할 수 없습니다."}


@pytest.fixture
def rev(mkt, agent_http) -> str:
    review_id, run = new_review(mkt)
    finish(agent_http, run, review_id)
    return review_id


def ask(c, rev: str, **body) -> str:
    r = c.post(f"{API}/reviews/{rev}/ra-runs", json=body)
    assert r.status_code == 202, r.text
    return r.json()["runId"]


def ok(r) -> None:
    assert r.status_code == 200, r.text


def test_request_fields_reach_agent(mkt, agent, rev):
    ask(mkt, rev, emphasisPoints=["원재료", "맛", "맛"], baseCopy="바탕 문구", additionalProductInfo={"MAIN_INGREDIENT": " 여주 추출액 "})
    job = agent.last()
    assert job["emphasisPoints"] == ["원재료", "맛"] and job["baseCopy"] == "바탕 문구"
    assert job["additionalProductInfo"] == {"MAIN_INGREDIENT": "여주 추출액"} and job["previousSuggestions"] == []


def test_request_without_body_still_works(mkt, agent, rev):
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs").status_code == 202
    job = agent.last()
    assert (job["emphasisPoints"], job["baseCopy"], job["previousSuggestions"], job["additionalProductInfo"], job["skippedInfo"]) == ([], None, [], {}, [])


@pytest.mark.parametrize("body", [
    {"emphasisPoints": ["가격"]}, {"emphasisPoints": ["인정 기능성"]}, {"baseCopy": " "}, {"baseCopy": "가" * 2001},
    {"additionalProductInfo": {"PRICE": "1000원"}}, {"additionalProductInfo": {"MAIN_INGREDIENT": " "}},
    {"additionalProductInfo": {"MAIN_INGREDIENT": "가" * 501}},
])  # fmt: skip
def test_invalid_request_is_422(mkt, agent, rev, body):
    sent = len(agent.jobs)
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs", json=body).status_code == 422
    assert len(agent.jobs) == sent


def test_approved_function_allowed_for_health_functional_food(mkt, agent_http):
    review_id, run = new_review(mkt, productCategory="HEALTH_FUNCTIONAL_FOOD")
    finish(agent_http, run, review_id)
    ask(mkt, review_id, emphasisPoints=["인정 기능성"])


def test_same_key_with_other_request_is_409(mkt, rev):
    h = {"Idempotency-Key": "ra-1"}
    a = mkt.post(f"{API}/reviews/{rev}/ra-runs", json={"emphasisPoints": ["맛"]}, headers=h)
    b = mkt.post(f"{API}/reviews/{rev}/ra-runs", json={"emphasisPoints": ["맛"]}, headers=h)
    assert a.json() == b.json()
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs", json={"emphasisPoints": ["원재료"]}, headers=h).status_code == 409


@pytest.mark.parametrize("count", [1, 2, 3])
def test_one_to_three_items(mkt, agent_http, rev, count):
    run = ask(mkt, rev, emphasisPoints=["맛"])
    ok(complete(agent_http, run, rev, suggestion=suggested(ITEMS[:count], excluded=[{"reason": "효능 표현"}])))
    d = detail(mkt, rev)
    assert d["suggestion"]["items"] == ITEMS[:count] and d["suggestion"]["text"] == "추천 문구 1"
    assert d["allowedActions"] == ["RECHECK_SUGGESTION", "DISMISS_SUGGESTION"]
    [h] = d["suggestionHistory"]
    assert h["runId"] == run and h["canRecheck"] and h["emphasisPoints"] == ["맛"] and h["reply"] is None and h["error"] is None
    assert h["suggestion"] == suggested(ITEMS[:count], excluded=[{"reason": "효능 표현"}])


@pytest.mark.parametrize("body", [{"suggestion": NEEDS_INFO}, {"suggestion": UNSAFE}, {"reply": REJECTED}], ids=["info", "unsafe", "rejected"])
def test_results_without_copy_allow_asking_again(mkt, agent_http, rev, body):
    ok(complete(agent_http, ask(mkt, rev), rev, **body))
    d = detail(mkt, rev)
    assert d["runStatus"] == "SUCCEEDED" and d["suggestion"] is None and d["allowedActions"] == ["RUN_RA", "CANCEL"]
    [h] = d["suggestionHistory"]
    assert h["canRecheck"] is False
    if "reply" in body:
        assert h["reply"] == REJECTED and h["suggestion"] is None
    else:
        assert h["suggestion"]["outcome"] == body["suggestion"]["outcome"] and h["reply"] is None


@pytest.mark.parametrize(("body", "expected"), [
    ({"suggestion": suggested([])}, {("suggestion.items", "REQUIRED")}),
    ({"suggestion": suggested(ITEMS + ITEMS[:1])}, {("suggestion.items", "INVALID")}),
    ({"suggestion": suggested(reason=None)}, {("suggestion.reason", "REQUIRED")}),
    ({"suggestion": suggested(neededInfo=NEEDED)}, {("suggestion.neededInfo", "INVALID")}),
    ({"suggestion": {**NEEDS_INFO, "neededInfo": []}}, {("suggestion.neededInfo", "REQUIRED")}),
    ({"suggestion": {**NEEDS_INFO, "items": ITEMS}}, {("suggestion.items", "INVALID")}),
    ({"suggestion": {**UNSAFE, "excluded": []}}, {("suggestion.excluded", "REQUIRED")}),
    ({"suggestion": {**UNSAFE, "outcome": "FAILED"}}, {("suggestion.outcome", "INVALID")}),
    ({"suggestion": suggested(), "reply": REJECTED}, {("reply", "INVALID")}),
    ({"reply": {**REJECTED, "reason": "OTHER"}}, {("reply.reason", "INVALID")}),
    ({}, {("suggestion", "REQUIRED")}),
])  # fmt: skip
def test_invalid_completion_is_422(mkt, agent_http, rev, body, expected):
    r = complete(agent_http, ask(mkt, rev), rev, **body)
    assert r.status_code == 422
    assert {(e["field"], e["code"]) for e in r.json()["error"]["fieldErrors"]} == expected


def test_product_info_is_saved_apart_from_submission(mkt, mkt_b, agent, agent_http, rev):
    before = detail(mkt, rev)
    ok(complete(agent_http, ask(mkt, rev), rev, suggestion=NEEDS_INFO))
    ok(complete(agent_http, ask(mkt, rev, additionalProductInfo={"MAIN_INGREDIENT": "여주"}), rev, suggestion=suggested()))
    d = detail(mkt, rev)
    assert d["additionalProductInfo"] == {"MAIN_INGREDIENT": "여주"}
    assert d["mainIngredients"] == before["mainIngredients"] and d["text"] == before["text"]
    ask(mkt, rev, additionalProductInfo={"INTAKE_METHOD": "하루 한 포"})
    assert agent.last()["additionalProductInfo"] == {"MAIN_INGREDIENT": "여주", "INTAKE_METHOD": "하루 한 포"}
    other = detail(mkt_b, rev)
    assert other["additionalProductInfo"] == {} and other["suggestionHistory"] == []


def test_rejected_input_is_not_kept(mkt, agent, agent_http, rev):
    run = ask(mkt, rev, baseCopy="010-0000-0000", additionalProductInfo={"PRODUCT_FEATURE": "010-0000-0000"})
    ok(complete(agent_http, run, rev, reply=REJECTED))
    with SessionLocal() as db:
        assert "010-" not in str(db.get(ReviewRun, run).suggest_request)
        assert db.get(Review, rev).additional_product_info == {}
    ask(mkt, rev)
    assert agent.last()["additionalProductInfo"] == {}


def test_continue_keeps_earlier_copies(mkt, agent, agent_http, rev):
    """이어서 받은 추천이 실패해도 앞선 문구로 재심의할 수 있고, 재심의하면 나머지는 닫힌다."""
    first = ask(mkt, rev)
    ok(complete(agent_http, first, rev, suggestion=suggested(ITEMS[:2])))
    second = ask(mkt, rev, baseCopy="추천 문구 1")
    assert agent.last()["previousSuggestions"] == ["추천 문구 1", "추천 문구 2"]
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs").status_code == 409  # 실행 중에는 하나만
    ok(complete(agent_http, second, rev, suggestion=suggested(ITEMS[2:])))
    assert detail(mkt, rev)["suggestion"]["runId"] == second
    third = ask(mkt, rev)
    fail(agent_http, third, rev)
    d = detail(mkt, rev)
    assert d["allowedActions"] == ["RECHECK_SUGGESTION", "DISMISS_SUGGESTION"]
    assert [(h["runId"], h["canRecheck"]) for h in d["suggestionHistory"]] == [(first, True), (second, True), (third, False)]
    assert d["suggestionHistory"][2]["error"]["code"] == "SEARCH_FAILED"

    r = mkt.post(f"{API}/reviews/{rev}/ra-runs/{first}/recheck", json={"text": "추천 문구 2"})
    assert r.status_code == 202 and agent.last()["text"] == "추천 문구 2"
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{second}/recheck").status_code == 409
    finish(agent_http, r.json()["runId"], rev)
    d = detail(mkt, rev)
    assert d["report"]["version"] == 2 and d["suggestion"] is None and d["suggestionHistory"] == []  # 새 보고서에서 다시 시작
    ask(mkt, rev)
    assert agent.last()["previousSuggestions"] == ["추천 문구 1", "추천 문구 2", "추천 문구 3"]


def test_dismiss_closes_all(mkt, agent_http, rev):
    for _ in range(2):
        run = ask(mkt, rev)
        ok(complete(agent_http, run, rev, suggestion=suggested()))
    r = mkt.post(f"{API}/reviews/{rev}/ra-runs/{run}/dismiss")
    assert r.status_code == 200 and r.json()["suggestion"] is None and r.json()["allowedActions"] == ["RUN_RA", "CANCEL"]


def test_failed_suggestion_never_blocks_new_request(mkt, agent_http, rev):
    run = ask(mkt, rev, emphasisPoints=["맛"])
    for _ in range(2):
        fail(agent_http, run, rev)
        run = mkt.post(f"{API}/review-runs/{run}/retry").json()["runId"]
    fail(agent_http, run, rev)
    d = detail(mkt, rev)
    assert d["allowedActions"] == ["RUN_RA", "CANCEL"]
    assert [h["runId"] for h in d["suggestionHistory"]] == [run]  # 재시도한 실패는 마지막 하나만
    fail(agent_http, ask(mkt, rev), rev, INPUT_ERROR)
    assert detail(mkt, rev)["allowedActions"] == ["RUN_RA", "CANCEL"]


def test_retry_sends_same_request(mkt, agent, agent_http, rev):
    run = ask(mkt, rev, emphasisPoints=["맛"], additionalProductInfo={"PRODUCT_FEATURE": "착즙"})
    fail(agent_http, run, rev)
    assert mkt.post(f"{API}/review-runs/{run}/retry").status_code == 202
    assert agent.last()["emphasisPoints"] == ["맛"] and agent.last()["additionalProductInfo"] == {"PRODUCT_FEATURE": "착즙"}


def test_only_author_can_request(mkt_b, rev):
    assert mkt_b.post(f"{API}/reviews/{rev}/ra-runs", json={"emphasisPoints": ["맛"]}).status_code == 403


def test_list_and_dashboard_match_detail(mkt, agent_http, rev):
    """앞선 추천이 남아 있으면 최근 추천이 실패해도 '추천 문구 확인'으로 센다."""
    ok(complete(agent_http, ask(mkt, rev), rev, suggestion=suggested()))
    fail(agent_http, ask(mkt, rev), rev)
    [row] = mkt.get(f"{API}/reviews").json()["items"]
    assert row["allowedActions"] == detail(mkt, rev)["allowedActions"]
    tasks = mkt.get(f"{API}/dashboard").json()["tasks"]
    assert tasks["suggestionToCheck"] == 1 and tasks["unsuitableToAct"] == 0


def test_old_saved_and_old_agent_format(mkt, agent, agent_http, rev):
    """배포 전 저장된 {text, rationale, status} 행과 예전 Agent 형식도 읽는다."""
    run = suggest(mkt, agent_http, rev)
    with SessionLocal() as db:
        db.get(ReviewRun, run).suggestion = {**SUGGESTION, "status": "PENDING"}
        db.commit()
    d = detail(mkt, rev)
    assert d["suggestion"]["items"] == [{"text": SUGGESTION["text"], "reason": SUGGESTION["rationale"]}]
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{run}/recheck").status_code == 202
    assert agent.last()["text"] == SUGGESTION["text"]


def test_events_polling_sees_timeout(mkt, rev):
    """진행 단계만 조회해도 180초가 지나면 FAILED로 바뀐다."""
    run = ask(mkt, rev)
    assert mkt.get(f"{API}/review-runs/{run}/events").json()["runStatus"] in ("QUEUED", "RUNNING")
    with SessionLocal() as db:
        db.get(ReviewRun, run).created_at = utcnow() - timedelta(seconds=181)
        db.commit()
    assert mkt.get(f"{API}/review-runs/{run}/events").json()["runStatus"] == "FAILED"
    assert mkt.get(f"{API}/review-runs/{run}").json()["error"] == {
        "code": "RUN_TIMEOUT", "message": "추천 문구 생성 시간이 초과되었습니다. 다시 시도해 주세요.", "retryable": True,
    }  # fmt: skip


@pytest.mark.parametrize(("step", "data", "ok_"), [
    ("SUGGEST_ANALYZING", {"expressions": ["혈당 관리"]}, True), ("SUGGEST_ANALYZING", {"expressions": "혈당"}, False),
    ("SUGGEST_WRITING", {"count": 3}, True), ("SUGGEST_WRITING", {"count": 4}, False), ("SUGGEST_WRITING", None, True),
    ("SUGGEST_CHECKING", {"current": 2, "total": 3}, True), ("SUGGEST_CHECKING", {"current": 3, "total": 2}, False),
    ("SUGGEST_DRAFT", {"drafts": ["매일 한 포로"]}, True), ("SUGGEST_DRAFT", {"drafts": []}, False),
    ("SUGGEST_DRAFT", {"drafts": ["a", "b", "c", "d"]}, False), ("SUGGEST_DRAFT", {"drafts": ["x" * 1001]}, False),
    ("SUGGEST_CHECKING", {"current": 1, "total": 3, "text": "문구", "result": "PASSED"}, True),
    ("SUGGEST_CHECKING", {"current": 1, "total": 3, "text": "문구", "result": "MAYBE"}, False),
    ("SUGGEST_CHECKING", {"current": 1, "total": 3, "result": "CHECKING"}, True), ("SUGGEST_DRAFT", {"count": 2}, True),
])  # fmt: skip
def test_suggest_progress_data(mkt, agent_http, rev, step, data, ok_):
    event = {"seq": 1, "step": step, "status": "STARTED", "occurredAt": "2026-12-17T14:00:00+09:00", "data": data}
    r = agent_http.post(f"{INTERNAL}/review-runs/{ask(mkt, rev)}/events", json={"events": [event]})
    assert r.json()["stored"] == int(ok_)


def test_stop_allows_new_request_and_ignores_late_result(mkt, agent_http, rev):
    first = ask(mkt, rev)
    ok(complete(agent_http, first, rev, suggestion=suggested()))
    run = ask(mkt, rev)
    for _ in range(2):  # 두 번 눌러도 같은 결과
        r = mkt.post(f"{API}/review-runs/{run}/stop")
        assert r.status_code == 200 and r.json()["runStatus"] == "FAILED" and r.json()["error"]["code"] == "STOPPED_BY_USER"
    late = complete(agent_http, run, rev, suggestion=suggested())
    assert late.status_code == 409 and late.json()["error"]["code"] == "STATE_CONFLICT"
    d = detail(mkt, rev)
    assert [h["canRecheck"] for h in d["suggestionHistory"]] == [True, False]  # 앞선 문구는 그대로
    ask(mkt, rev)


def test_stop_rules(mkt, mkt_b, agent_http, rev):
    run = ask(mkt, rev)
    assert mkt_b.post(f"{API}/review-runs/{run}/stop").status_code == 403
    ok(complete(agent_http, run, rev, suggestion=suggested()))
    assert mkt.post(f"{API}/review-runs/{run}/stop").status_code == 409  # 이미 끝남
    assert detail(mkt, rev)["suggestion"]["runId"] == run
    _, screening = new_review(mkt)
    assert mkt.post(f"{API}/review-runs/{screening}/stop").status_code == 409  # 심의는 중지 대상이 아님
    assert mkt.post(f"{API}/review-runs/run_none/stop").status_code == 404


def test_history_restores_request_bubble_and_elapsed(mkt, agent, agent_http, rev):
    run = ask(mkt, rev, emphasisPoints=["맛"], additionalProductInfo={"INTAKE_METHOD": "하루 한 포"}, skippedInfo=["MAIN_INGREDIENT"])
    assert agent.last()["skippedInfo"] == ["MAIN_INGREDIENT"]
    assert detail(mkt, rev)["suggestionHistory"][0]["finishedAt"] is None
    ok(complete(agent_http, run, rev, suggestion=suggested()))
    [h] = detail(mkt, rev)["suggestionHistory"]
    assert h["additionalProductInfo"] == {"INTAKE_METHOD": "하루 한 포"} and h["skippedInfo"] == ["MAIN_INGREDIENT"]
    ask(mkt, rev, skippedInfo=["INTAKE_METHOD", "ORIGIN_MANUFACTURING"])  # 값을 입력해 둔 정보는 빼지 않는다
    assert agent.last()["skippedInfo"] == ["ORIGIN_MANUFACTURING"]
    assert h["finishedAt"] >= h["createdAt"] and h["draft"] is None


def test_draft_is_restored_until_recheck(mkt, mkt_b, agent_http, rev):
    first = ask(mkt, rev)
    ok(complete(agent_http, first, rev, suggestion=suggested(ITEMS[:2])))
    second = ask(mkt, rev)
    draft = lambda c, run, **b: c.put(f"{API}/reviews/{rev}/ra-runs/{run}/draft", json=b).status_code  # noqa: E731
    drafts = lambda: [h["draft"] for h in detail(mkt, rev)["suggestionHistory"]]  # noqa: E731
    assert draft(mkt, first, itemIndex=1, text="고치는 중") == 204  # 이어서 추천받는 중에도 저장
    assert draft(mkt, second, itemIndex=0, text="문구") == 404  # 아직 결과 없음
    assert drafts() == [{"itemIndex": 1, "text": "고치는 중"}, None]
    ok(complete(agent_http, second, rev, suggestion=suggested(ITEMS[2:])))
    assert draft(mkt, second, itemIndex=0, text="") == 204
    assert drafts() == [None, {"itemIndex": 0, "text": ""}]  # 마지막 하나만
    assert draft(mkt, second, itemIndex=1, text="문구") == 422  # 문구가 1개뿐
    assert draft(mkt, second, itemIndex=0, text="가" * 2001) == 422
    assert draft(mkt_b, second, itemIndex=0, text="문구") == 403
    assert mkt.post(f"{API}/reviews/{rev}/ra-runs/{second}/recheck", json={"text": "최종"}).status_code == 202
    assert draft(mkt, first, itemIndex=0, text="문구") == 409
    assert drafts() == [None, None]


def test_notification_tells_item_count(mkt, agent_http, rev):
    ok(complete(agent_http, ask(mkt, rev), rev, suggestion=suggested(ITEMS[:2])))
    assert "추천 문구 2개가 준비되었습니다" in mkt.get(f"{API}/notifications").text


def test_agent_down_message_depends_on_stage(mkt, agent, rev):
    agent.down = True
    message = lambda run: mkt.get(f"{API}/review-runs/{run}").json()["error"]["message"]  # noqa: E731
    assert message(ask(mkt, rev)) == "추천 문구를 만드는 서버에 연결하지 못했습니다. 다시 시도해 주세요."
    assert message(new_review(mkt)[1]) == "AI 검토 서버에 연결하지 못했습니다. 다시 검토해 주세요."
