"""등록 정보와 일치하지만 확인되지 않은 말은 법무가 증빙을 확인해야 게시할 수 있다. 확인은 그 보고서의 그 문구에만 쓴다."""
import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.models import ReviewRun
from tests.helpers import API, complete, detail, finish, new_review, report
from tests.test_publish_gate import read
from tests.test_suggestion_api import ask, ok, suggested

V = "a" * 64
INFO = {"PRODUCT_FEATURE": "1포 80ml, 30포 구성", "ORIGIN_MANUFACTURING": "원산지: 국산"}
COPY = "여주를 담은 80ml 여주즙, 30포 구성"
NOTE = "[확인 필요] 편집 초안입니다. 게시 전 다음 내용의 근거를 확인해 주세요. 80ml, 30포"
PAPER = "품목제조보고서 2026-0001"


@pytest.fixture(autouse=True)
def required(monkeypatch):
    monkeypatch.setattr(settings, "publish_fact_check", "required")


def unread(text):
    return read(text, (0, len(text), "UNVERIFIED"))


def checked(mkt, agent_http, text=COPY, note=NOTE, records=None, info=INFO, rev=None, decision="SUITABLE"):
    """추천을 받고, 문구를 직접 고쳐 재심의까지 끝낸다. (검토 건, 재심의 실행)"""
    if rev is None:
        rev, first = new_review(mkt, "여주즙", mainIngredients=["여주"], productCategory="GENERAL_FOOD", text="여주즙 광고")
        finish(agent_http, first, rev)
    run = ask(mkt, rev, **({"additionalProductInfo": info} if info else {}))
    ok(complete(agent_http, run, rev, suggestion=suggested([{"text": "다른 추천 문구", "reason": "추천"}]), verification={"states": ["DRAFT"], "version": V}))
    run = mkt.post(f"{API}/reviews/{rev}/ra-runs/{run}/recheck", json={"text": text}).json()["runId"]
    ok(complete(agent_http, run, rev, report=report(decision, improvementNote=note),
                verification={"states": ["DRAFT"], "version": V}, claimRecords=records or unread(text)))
    return rev, run


def opinion(client, rev, mkt, evidence=None):
    sub = detail(mkt, rev)["legal"]["submissionId"]
    client.post(f"{API}/legal-submissions/{sub}/start")
    seen = client.get(f"{API}/legal-submissions/{sub}").json()["factEvidence"]
    body = {"reason": "검토 의견"}
    if evidence is not None:
        body["factEvidence"] = evidence(seen["items"]) if callable(evidence) else evidence
    return seen, client.post(f"{API}/legal-submissions/{sub}/opinion", json=body)


def every(items):
    return [{"text": i["text"], "evidence": PAPER} for i in items]


def publish(mkt, rev, text=COPY):
    now = detail(mkt, rev)
    listed = next(x for x in mkt.get(f"{API}/reviews", params={"size": 100}).json()["items"] if x["reviewId"] == rev)
    can = "PUBLISH" in now["allowedActions"]
    assert ("PUBLISH" in listed["allowedActions"]) == can
    assert mkt.post(f"{API}/reviews/{rev}/close", json={"closeType": "PUBLISHED", "publishedText": text}).status_code == (200 if can else 409)
    return can


def test_registered_facts_are_published_only_after_legal_evidence(mkt, legal, agent_http):
    rev, run = checked(mkt, agent_http)
    assert not publish(mkt, rev)
    seen, sent = opinion(legal, rev, mkt, every)
    assert sent.status_code == 200 and {i["text"] for i in seen["items"]} == {"여주를 담은", "80ml", "30포"} and not seen["confirmed"]
    kept = detail(mkt, rev)["legal"]["factEvidence"]
    assert kept["confirmed"] and kept["reportVersion"] == detail(mkt, rev)["report"]["version"] and kept["items"][0]["evidence"] == PAPER
    with SessionLocal() as db:
        done = db.get(ReviewRun, run).suggest_request["factCheck"]["confirmation"]
    assert done["reportRunId"] == run and done["textHash"] and done["by"] and done["submissionId"]
    assert mkt.post(f"{API}/reviews/{rev}/close", json={"closeType": "PUBLISHED", "publishedText": COPY + " 1봉 999g"}).status_code == 409
    assert publish(mkt, rev)


@pytest.mark.parametrize("evidence", [None, [], lambda items: every(items)[:-1]])
def test_an_opinion_without_every_evidence_does_not_open_publishing(mkt, legal, agent_http, evidence):
    rev, _ = checked(mkt, agent_http)
    assert opinion(legal, rev, mkt, evidence)[1].status_code == 200
    assert not publish(mkt, rev)


def test_evidence_for_something_not_listed_is_refused(mkt, legal, agent_http):
    rev, _ = checked(mkt, agent_http)
    assert opinion(legal, rev, mkt, [{"text": "1봉 999g", "evidence": PAPER}])[1].status_code == 422
    assert opinion(legal, rev, mkt, [{"text": "80ml", "evidence": " "}])[1].status_code == 422
    assert detail(mkt, rev)["legal"]["legalStatus"] == "IN_REVIEW"


def test_serving_context_can_be_confirmed_with_the_evidence_item_text(mkt, legal, agent_http):
    text = "요거트에도 잘 어울리는 볶은 귀리"
    rev, run = new_review(mkt, "볶은 귀리", mainIngredients=["귀리"], text="볶은 귀리 광고")
    finish(agent_http, run, rev)
    checked(mkt, agent_http, rev=rev, text=text, info={"INTAKE_METHOD": "요거트에 뿌려 드세요"})
    assert not publish(mkt, rev, text)
    seen, sent = opinion(legal, rev, mkt, every)
    assert [item["text"] for item in seen["items"]] == ["요거트에도"]
    assert sent.status_code == 200 and publish(mkt, rev, text)


@pytest.mark.parametrize("title, ingredient, text, info", [
    ("볶은 귀리", "귀리", "요거트 토핑으로 즐겨 보세요", {"INTAKE_METHOD": "성인만, 요거트에 뿌려 드세요"}),
    ("배즙", "배", "배 음료 1팩 90ml씩 15팩, 총 내용량 90ml", {"PRODUCT_FEATURE": "1팩 90ml, 15팩 구성"}),
    ("배즙", "배", "배 음료 1팩 90ml씩 15팩 구성", {"PRODUCT_FEATURE": "1팩 90ml, 15팩 구성. 단, 5팩 구성만 판매합니다"}),
    ("배즙", "배", "오늘 아침부터 배 원료를 사용한 배즙", {"PRODUCT_FEATURE": "1팩 90ml, 15팩 구성"}),
])
def test_a_mismatched_basis_or_condition_cannot_be_confirmed(mkt, legal, agent_http, title, ingredient, text, info):
    rev, run = new_review(mkt, title, mainIngredients=[ingredient], text=f"{title} 광고")
    finish(agent_http, run, rev)
    checked(mkt, agent_http, rev=rev, text=text, info=info)
    seen, sent = opinion(legal, rev, mkt)
    assert seen is None and sent.status_code == 200 and not publish(mkt, rev, text)


@pytest.mark.parametrize("origin,allowed", [("중국산 콩", True), ("국산 콩", False), (None, False)])
def test_a_registered_share_still_needs_its_claimed_origin(mkt, legal, agent_http, origin, allowed):
    text = "콩 중국산 60%를 담은 콩물"
    info = {"PRODUCT_FEATURE": "콩 60%"}
    if origin:
        info["ORIGIN_MANUFACTURING"] = origin
    rev, run = new_review(mkt, "콩물", mainIngredients=["콩"], text="콩물 광고")
    finish(agent_http, run, rev)
    checked(mkt, agent_http, rev=rev, text=text, info=info)
    assert not publish(mkt, rev, text)
    seen, sent = opinion(legal, rev, mkt, every if allowed else None)
    assert sent.status_code == 200
    if allowed:
        assert {item["text"] for item in seen["items"]} == {"콩 중국산 60%", "중국산"}
    else:
        assert seen is None
    assert publish(mkt, rev, text) is allowed


def test_a_manufacturing_country_does_not_confirm_additional_qualifiers(mkt, legal, agent_http):
    text = "국내에서 안전하게 제조한 콩물"
    rev, run = new_review(mkt, "콩물", mainIngredients=["콩"], text="콩물 광고")
    finish(agent_http, run, rev)
    checked(mkt, agent_http, rev=rev, text=text, info={"ORIGIN_MANUFACTURING": "국내 제조"})
    seen, sent = opinion(legal, rev, mkt)
    assert seen is None and sent.status_code == 200 and not publish(mkt, rev, text)


@pytest.mark.parametrize("text", [
    "여주즙 1봉 999g", "여주를 담은 80ml 여주즙, 31포 구성", "여주즙 80ml 30포, 하루 한 포", "수제 여주즙 80ml", "중국산 여주를 담은 여주즙 80ml",
    "여주 80ml를 담은 여주즙", "혈당을 낮춰 주는 여주즙 80ml", "가마솥에 고은 여주즙 80ml", "HACCP 인증 여주즙 80ml"])
def test_unregistered_or_conflicting_facts_cannot_be_confirmed(mkt, legal, agent_http, text):
    """Agent가 놓쳐도 백엔드가 저장된 제품 정보로 다시 읽어 막는다."""
    rev, _ = checked(mkt, agent_http, text)
    seen, sent = opinion(legal, rev, mkt, [{"text": text, "evidence": PAPER}])
    assert seen is None and sent.status_code == 409
    assert opinion(legal, rev, mkt)[1].status_code == 200 and not publish(mkt, rev, text)


def test_agent_cannot_hide_a_figure_as_no_claim(mkt, legal, agent_http):
    text = "여주즙 80ml, 1봉 999g"
    cut = text.index(",")
    rev, _ = checked(mkt, agent_http, text, records=read(text, (0, cut, "UNVERIFIED"), (cut, len(text), "NOT_A_CLAIM")))
    assert opinion(legal, rev, mkt)[0] is None


@pytest.mark.parametrize("note", ["확인 필요 정보 — 인정 기능성", NOTE + " 확인 필요 — 문구의 제품 근거를 확인해 주세요.", "확인 필요 — 제품 사실 확인을 마치지 못했습니다."])
def test_other_open_questions_are_not_settled_by_evidence(mkt, legal, agent_http, note):
    rev, _ = checked(mkt, agent_http, note=note)
    assert opinion(legal, rev, mkt)[0] is None and not publish(mkt, rev)


def test_confirmation_does_not_carry_over_to_an_edited_copy(mkt, legal, agent_http):
    rev, _ = checked(mkt, agent_http)
    opinion(legal, rev, mkt, every)
    checked(mkt, agent_http, "여주즙 80ml 30포", info=None, rev=rev)
    assert "PUBLISH" not in detail(mkt, rev)["allowedActions"]
    opinion(legal, rev, mkt)
    assert not publish(mkt, rev, "여주즙 80ml 30포")


def test_changing_the_registered_information_drops_the_confirmation(mkt, legal, agent_http):
    rev, _ = checked(mkt, agent_http)
    opinion(legal, rev, mkt, every)
    run = ask(mkt, rev, additionalProductInfo={"PRODUCT_FEATURE": "1포 70ml, 30포 구성"})
    ok(complete(agent_http, run, rev, suggestion={"outcome": "NEEDS_INFO", "reason": "정보가 필요합니다.",
                                                  "neededInfo": [{"code": "INTAKE_METHOD", "label": "섭취 방법", "reason": "필요합니다."}]}))
    assert "PUBLISH" not in detail(mkt, rev)["allowedActions"] and not publish(mkt, rev)


def test_registered_information_reaches_the_recheck_job(mkt, agent, agent_http):
    checked(mkt, agent_http)
    assert agent.last()["stage"] == "RA_RECHECK" and agent.last()["additionalProductInfo"] == INFO


def test_only_the_assigned_lawyer_can_confirm(mkt, legal, agent_http):
    rev, _ = checked(mkt, agent_http)
    sub = detail(mkt, rev)["legal"]["submissionId"]
    assert mkt.post(f"{API}/legal-submissions/{sub}/opinion", json={"reason": "의견", "factEvidence": [{"text": "80ml", "evidence": PAPER}]}).status_code == 403
