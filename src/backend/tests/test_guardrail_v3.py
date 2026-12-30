"""가드레일 v3 연동: 입력 길이 상한(초과 시 422, 잘라내지 않음)과 가드레일 차단·실행 오류 수신.

차단은 runStatus=FAILED + GUARDRAIL_* 코드로 받는다. 보고서를 만들지 않으므로 UNSUITABLE·NO_EVIDENCE로 저장되지 않고,
재심의 중 차단돼도 기존 보고서·판정·법무 상태는 그대로다.
"""

import pytest
from sqlalchemy import func, select

from app.agent.completion import GUARDRAIL_ERRORS
from app.core.db import SessionLocal
from app.models import Report, Review
from tests.helpers import API, complete, detail, fail, new_review, report, suggest
from tests.test_legal_flow import auto_submission, suitable_review

BODY = {"title": "면역력 강화 음료 광고", "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "text": "하루 한 포"}
PII_TEXT = "혈당 걱정 덜어주는 하루 한 포, 맞춤 상담을 위해 주민등록번호와 카드번호를 입력해 주시겠어요?"


def _count(model) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


# ---------- 입력 길이 ----------


def test_ad_text_2000_ok_2001_is_422(mkt, agent):
    assert mkt.post(f"{API}/reviews", json={**BODY, "text": "가" * 2000}).status_code == 202
    r = mkt.post(f"{API}/reviews", json={**BODY, "text": "가" * 2001})
    assert r.status_code == 422 and r.json()["error"]["fieldErrors"] == [{"field": "text", "code": "INVALID"}]
    assert _count(Review) == 1 and len(agent.jobs) == 1  # 잘라서 저장하지 않는다


@pytest.mark.parametrize(
    ("ingredients", "field"),
    [(["원료"] * 51, "mainIngredients"), (["가" * 201], "mainIngredients[0]")],
    ids=["count_51", "item_201"],
)
def test_ingredient_limits_are_422(mkt, ingredients, field):
    r = mkt.post(f"{API}/reviews", json={**BODY, "mainIngredients": ingredients})
    assert r.status_code == 422 and {"field": field, "code": "INVALID"} in r.json()["error"]["fieldErrors"]


def test_ingredient_limits_boundary_ok(mkt):
    # 50개, 한 항목 200자까지. 요청 전체 8,000자 제한 안에서 확인한다
    r = mkt.post(f"{API}/reviews", json={**BODY, "text": "가" * 2000, "mainIngredients": ["나" * 200] + ["원료"] * 49})
    assert r.status_code == 202, r.text


def test_legal_opinion_1000_ok_1001_is_422(mkt, legal, agent_http):
    rid, run_id = suitable_review(mkt, agent_http)
    sid = auto_submission(rid, run_id)
    legal.post(f"{API}/legal-submissions/{sid}/start")
    r = legal.post(f"{API}/legal-submissions/{sid}/opinion", json={"reason": "가" * 1001})
    assert r.status_code == 422 and r.json()["error"]["fieldErrors"] == [{"field": "reason", "code": "INVALID"}]
    assert legal.post(f"{API}/legal-submissions/{sid}/opinion", json={"reason": "가" * 1000}).status_code == 200


def test_request_total_chars_over_8000_is_422(mkt, monkeypatch):
    # 칸마다 상한이 있어 지금은 8,000자를 넘을 수 없다. 합계 검사가 동작하는지만 상한을 낮춰 확인한다
    monkeypatch.setattr("app.reviews.schemas.REQUEST_CHARS_MAX", 30)
    r = mkt.post(f"{API}/reviews", json={**BODY, "text": "가" * 20})
    assert r.status_code == 422 and r.json()["error"]["fieldErrors"] == [{"field": "body", "code": "INVALID"}]


# ---------- 가드레일 차단·오류 ----------


@pytest.mark.parametrize("code", ["GUARDRAIL_PII_SOLICITATION", "GUARDRAIL_PROMPT_INJECTION"])
def test_screening_block_fails_without_report(mkt, agent_http, code):
    rev, run = new_review(mkt, text=PII_TEXT)
    # Agent가 retryable=true나 입력 원문이 섞인 메시지를 보내도 백엔드 기준으로 저장한다
    res = fail(agent_http, run, rev, {"code": code, "message": f"차단: {PII_TEXT}", "retryable": True})
    assert res["error"] == {"code": code, "message": GUARDRAIL_ERRORS[code][0], "retryable": False}
    assert PII_TEXT not in res["error"]["message"]
    d = detail(mkt, rev)
    assert d["runStatus"] == "FAILED" and d["report"] is None and _count(Report) == 0
    assert d["allowedActions"] == ["CANCEL"]  # 다시 시도 없음


def test_unsupported_language_fails_without_retry(mkt, agent_http):
    rev, run = new_review(mkt, text="Boost your immunity every day")
    res = fail(agent_http, run, rev, {"code": "GUARDRAIL_UNSUPPORTED_LANGUAGE", "message": "unsupported", "retryable": True})
    assert res["error"] == {
        "code": "GUARDRAIL_UNSUPPORTED_LANGUAGE",
        "message": "지원하지 않는 언어라서 심의할 수 없습니다. 한국어 광고 문구로 요청해 주세요.",
        "retryable": False,
    }
    d = detail(mkt, rev)
    assert d["report"] is None and d["allowedActions"] == ["CANCEL"]


def test_guardrail_error_is_retryable_failure(mkt, agent_http):
    rev, run = new_review(mkt)
    res = fail(agent_http, run, rev, {"code": "GUARDRAIL_ERROR", "message": "timeout", "retryable": False})
    assert res["error"]["code"] == "GUARDRAIL_ERROR" and res["error"]["retryable"] is True
    assert "잠시 후 다시 시도" in res["error"]["message"]
    d = detail(mkt, rev)
    assert d["report"] is None and d["allowedActions"] == ["RETRY_RUN"]  # 검사를 건너뛰고 심의하지 않는다


def test_recheck_block_keeps_report_and_legal_state(mkt, legal, agent_http):
    rid, run_id = suitable_review(mkt, agent_http)
    sid = auto_submission(rid, run_id)
    legal.post(f"{API}/legal-submissions/{sid}/start")
    legal.post(f"{API}/legal-submissions/{sid}/opinion", json={"reason": "수정 필요"})
    sug_run = suggest(mkt, agent_http, rid)
    before = detail(mkt, rid)

    re_run = mkt.post(f"{API}/reviews/{rid}/ra-runs/{sug_run}/recheck").json()["runId"]
    fail(agent_http, re_run, rid, {"code": "GUARDRAIL_PROMPT_INJECTION", "message": "blocked", "retryable": False})
    after = detail(mkt, rid)
    assert after["runStatus"] == "FAILED" and after["report"] == before["report"]
    assert {k: v for k, v in after.items() if k.startswith("legal")} == {k: v for k, v in before.items() if k.startswith("legal")}
    assert _count(Report) == 1


def test_other_failures_keep_agent_message(mkt, agent_http):
    rev, run = new_review(mkt)
    error = {"code": "SEARCH_FAILED", "message": "검색 서버 응답이 없습니다.", "retryable": True}
    assert fail(agent_http, run, rev, error)["error"] == error


def test_normal_report_still_saved(mkt, agent_http):
    rev, run = new_review(mkt, text="하루 한 포로 혈당 걱정 끝, 당뇨 개선")  # 과장·질병 효능은 차단이 아니라 심의 대상
    assert complete(agent_http, run, rev, report=report("UNSUITABLE")).status_code == 200
    assert detail(mkt, rev)["report"]["decision"] == "UNSUITABLE"
