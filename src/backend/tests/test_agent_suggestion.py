"""Supervisor RA_SUGGEST 경로 → 백엔드 완료 통지 계약 (check_shape: RA_SUGGEST 성공은 suggestion만).

백엔드가 실제로 만든 RA_SUGGEST 작업 요청을 Agent 접수 서버·큐에 넣고, 워커 run_one이 추천 모델(가짜 HTTP)로
추천 문구를 만들어 진짜 완료 통지 API로 보낸다. 추천 문구는 최종 검증(가짜 검증기)을 통과한 것만 보내며
보고서 버전은 그대로이고, 재심의(RA_RECHECK)는 사용자가 [재작성]을 눌러야 만들어진다.
"""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from src.supervisor.fixed_review import FAILURES
from src.supervisor.main import create_app
from src.supervisor.review_jobs import ReviewJobStore
from src.supervisor.review_worker import run_one
from src.supervisor.suggestion import suggest_with_http
from tests.helpers import API, INTERNAL, detail, finish, new_review, run_of
from tests.test_review_flow import _send_to_legal_with_opinion


SUGGESTED = "하루 한 포, 맛있게 즐기는 건강한 습관."
RATIONALE = "기능성 표현을 빼고 섭취 습관 중심으로 바꿨습니다."
# 검증을 통과한 문구가 3개보다 적을 때 전체 사유 앞에 붙는 안내
PARTIAL_NOTE = "추천 문구를 3개 생성하려 했지만, 최종 검증을 통과한 문구가 1개뿐이어서 검증을 통과한 문구만 제공합니다. "


INGREDIENTS = ["유산균"]  # 주원료가 없으면 추천 문구를 만들지 않고 NEEDS_INFO로 답한다


def unused_judge(job, search):
    pytest.fail("RA_SUGGEST는 판정 모델을 부르지 않는다")


def passing_check(job, text):
    """추천 문구 최종 검증(재심의와 같은 검색·판정)을 통과했다고 답하는 가짜 검증기."""
    return {"schemaVersion": "1.0", "reviewId": job.review_id, "runStatus": "SUCCEEDED",
            "report": {"decision": "SUITABLE", "summary": "요약", "improvementNote": None, "findings": []}}


def request_suggestion(mkt, agent, agent_db):
    """[AI 추천 요청] → 백엔드가 보낸 작업 요청을 Agent 접수 서버로 넣는다."""
    r = mkt.post(f"{API}/reviews/{mkt.review_id}/ra-runs")
    assert r.status_code == 202, r.text
    run_id = r.json()["runId"]
    job = agent.last()
    assert job["stage"] == "RA_SUGGEST" and job["runId"] == run_id
    store = ReviewJobStore(agent_db)
    with TestClient(create_app(store, "agent-test")) as intake:
        accepted = intake.post(f"{INTERNAL}/review-jobs", json=job, headers={"Authorization": "Bearer agent-test"})
    assert accepted.status_code == 202
    return run_id, job, store


def model_suggester(seen, content=None):
    def respond(request):
        seen.append(json.loads(json.loads(request.content)["messages"][-1]["content"]))
        body = content if content is not None else {"text": SUGGESTED, "rationale": RATIONALE}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(body, ensure_ascii=False)}}]})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    return lambda job, avoid=(): suggest_with_http(client, "http://model.invalid/v1", "test-suggester", job, avoid=avoid)


def backend_notify(agent_http, codes=None):
    def notify(identifier, payload):
        path = f"{INTERNAL}/review-runs/{identifier}/completion"
        response = agent_http.post(path, json=payload)
        if codes is not None:
            codes.append(response.status_code)
        httpx.Response(response.status_code, request=httpx.Request("POST", f"http://testserver{path}")).raise_for_status()
    return notify


def test_suggestion_reaches_backend_without_report_or_auto_recheck(mkt, agent, agent_http, agent_db):
    rev, run = new_review(mkt, mainIngredients=INGREDIENTS)
    finish(agent_http, run, rev, "UNSUITABLE")  # v1
    mkt.review_id = rev
    sug_run, job, store = request_suggestion(mkt, agent, agent_db)
    jobs_before = len(agent.jobs)
    seen, codes = [], []

    assert run_one(store, sug_run, None, unused_judge, backend_notify(agent_http, codes), suggest=model_suggester(seen),
                   suggest_check=passing_check)
    assert codes == [200]

    prompt = seen[0]
    assert prompt["originalText"] == detail(mkt, rev)["text"]
    assert prompt["latestReport"]["reviewedText"] == job["baseReport"]["reviewedText"]
    assert prompt["latestReport"]["version"] == 1 and prompt["initialReport"] is None and prompt["legalOpinion"] is None

    d = detail(mkt, rev)
    assert d["suggestion"]["runId"] == sug_run
    assert (d["suggestion"]["text"], d["suggestion"]["rationale"]) == (SUGGESTED, RATIONALE)
    assert d["report"]["version"] == 1 and d["report"]["runId"] == run  # 추천은 보고서를 만들지 않는다
    assert d["allowedActions"] == ["RECHECK_SUGGESTION", "DISMISS_SUGGESTION"]
    assert len(agent.jobs) == jobs_before  # 재심의 작업을 자동으로 만들지 않는다
    assert run_of(mkt, sug_run)["runStatus"] == "SUCCEEDED"
    assert store.pending_completion(sug_run) is None


def test_suggestion_after_recheck_and_legal_opinion_uses_both_reports(mkt, agent, agent_http, agent_db):
    rev, run = new_review(mkt, mainIngredients=INGREDIENTS)
    mkt.review_id = rev
    finish(agent_http, run, rev, "UNSUITABLE")  # v1
    sug_run, _, store = request_suggestion(mkt, agent, agent_db)
    assert run_one(store, sug_run, None, unused_judge, backend_notify(agent_http), suggest=model_suggester([]),
                   suggest_check=passing_check)
    recheck_run = mkt.post(f"{API}/reviews/{rev}/ra-runs/{sug_run}/recheck").json()["runId"]
    finish(agent_http, recheck_run, rev, "SUITABLE")  # v2 적합 → 법무 검토
    _send_to_legal_with_opinion(rev, recheck_run, mkt.user_id, "‘건강한 습관’도 효능 암시로 보일 수 있습니다.")

    second_run, job, store = request_suggestion(mkt, agent, agent_db)
    seen = []
    content = {"text": "하루 한 포, 깔끔한 맛을 즐겨 보세요.", "rationale": "법무 의견에 따라 효능 암시를 뺐습니다."}
    assert run_one(store, second_run, None, unused_judge, backend_notify(agent_http), suggest=model_suggester(seen, content),
                   suggest_check=passing_check)

    prompt = seen[0]
    assert prompt["originalText"] == detail(mkt, rev)["text"]
    assert prompt["latestReport"]["reviewedText"] == SUGGESTED and prompt["latestReport"]["version"] == 2
    assert prompt["initialReport"]["version"] == 1 and prompt["initialReport"]["reviewedText"] == prompt["originalText"]
    assert prompt["legalOpinion"] == "‘건강한 습관’도 효능 암시로 보일 수 있습니다."
    assert detail(mkt, rev)["suggestion"]["text"] == content["text"]


@pytest.mark.parametrize(("content", "code"), [
    ({"text": SUGGESTED}, "INVALID_MODEL_OUTPUT"),
    (None, "MODEL_FAILED"),
])
def test_suggestion_failures_reach_backend_and_keep_the_report(mkt, agent, agent_http, agent_db, content, code):
    rev, run = new_review(mkt, mainIngredients=INGREDIENTS)
    mkt.review_id = rev
    finish(agent_http, run, rev, "UNSUITABLE")
    sug_run, _, store = request_suggestion(mkt, agent, agent_db)
    if content is None:
        def suggest(job, avoid=()):
            raise httpx.ReadTimeout("test timeout")
    else:
        suggest = model_suggester([], content)

    assert run_one(store, sug_run, None, unused_judge, backend_notify(agent_http), suggest=suggest,
                   suggest_check=passing_check)
    execution = run_of(mkt, sug_run)
    assert execution["runStatus"] == "FAILED"
    assert (execution["error"]["code"], execution["error"]["message"], execution["error"]["retryable"]) == (code, *FAILURES[code])
    d = detail(mkt, rev)
    assert d["suggestion"] is None and d["report"]["version"] == 1


def test_suggestion_callback_retry_resends_without_regenerating(mkt, agent, agent_http, agent_db):
    rev, run = new_review(mkt, mainIngredients=INGREDIENTS)
    mkt.review_id = rev
    finish(agent_http, run, rev, "UNSUITABLE")
    sug_run, _, store = request_suggestion(mkt, agent, agent_db)

    def interrupted(identifier, payload):
        raise httpx.ConnectError("test connection error")

    with pytest.raises(httpx.ConnectError):
        run_one(store, sug_run, None, unused_judge, interrupted, suggest=model_suggester([]), suggest_check=passing_check)
    saved = store.pending_completion(sug_run)
    assert saved["suggestion"] == {"outcome": "SUGGESTED", "reason": PARTIAL_NOTE + RATIONALE, "items": [{"text": SUGGESTED, "reason": RATIONALE}],
                                   "neededInfo": [], "excluded": []} and "report" not in saved

    def regenerate(job, avoid=()):
        pytest.fail("완료 통지 재전송은 추천을 다시 만들지 않는다")

    sent = []

    def notify(identifier, payload):
        sent.append(payload)
        backend_notify(agent_http)(identifier, payload)

    restarted = ReviewJobStore(agent_db)
    assert run_one(restarted, sug_run, None, unused_judge, notify, suggest=regenerate, suggest_check=passing_check)
    assert sent == [saved]
    assert restarted.pending_completion(sug_run) is None
    assert detail(mkt, rev)["suggestion"]["text"] == SUGGESTED


def test_suggestion_without_ingredients_reaches_backend_as_needs_info(mkt, agent, agent_http, agent_db):
    rev, run = new_review(mkt)  # 주원료 없음
    mkt.review_id = rev
    finish(agent_http, run, rev, "UNSUITABLE")
    sug_run, _, store = request_suggestion(mkt, agent, agent_db)

    def unused_suggest(job, avoid=()):
        pytest.fail("제품 정보가 부족하면 추천 문구를 만들지 않는다")

    codes = []
    assert run_one(store, sug_run, None, unused_judge, backend_notify(agent_http, codes), suggest=unused_suggest,
                   suggest_check=passing_check)
    assert codes == [200] and run_of(mkt, sug_run)["runStatus"] == "SUCCEEDED"


def test_suggestion_without_final_check_is_not_sent(mkt, agent, agent_http, agent_db):
    rev, run = new_review(mkt, mainIngredients=INGREDIENTS)
    mkt.review_id = rev
    finish(agent_http, run, rev, "UNSUITABLE")
    sug_run, _, store = request_suggestion(mkt, agent, agent_db)

    assert run_one(store, sug_run, None, unused_judge, backend_notify(agent_http), suggest=model_suggester([]))
    assert run_of(mkt, sug_run)["runStatus"] == "FAILED"
    assert detail(mkt, rev)["suggestion"] is None  # 검증하지 못한 문구는 화면에 오지 않는다
