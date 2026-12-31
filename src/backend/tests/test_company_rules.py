"""사례 모아보기·사내 규칙 (법무만): 사례 목록 → 자동 GPT 초안 → 승인 → 적합 보고서 대조 → 법무 보고서."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.security import utcnow
from app.library import drafting, rules
from app.library.drafting import DraftCase, DraftFailed, NoCommonReason, make_draft, outgoing_cases
from app.library.rule_check import find_phrases
from app.library.similar import is_fine, similar_to
from app.models import CompanyRule, LawProvision, RuleCheck
from tests.helpers import API, LAW, complete, finding, finish, new_review, report

GOOD = {"rule": "일반식품에 면역 기능 표현을 쓰지 않는다", "phrases": ["면역력을 높여", "면역력 강화"],
        "lawRefs": ["식품 등의 표시·광고에 관한 법률 제8조 제1항"], "reason": "모두 면역 기능 표현이다"}  # fmt: skip


@pytest.fixture
def gpt(monkeypatch):
    """가짜 GPT. sent에 외부로 나간 내용이 쌓인다. answer를 예외로 바꾸면 실패를 흉내 낸다. cases를 안 주면 받은 사례를 모두 쓴다."""

    class Fake:
        answer: object = GOOD
        sent: list = []

        def __call__(self, cases):
            self.sent = [*self.sent, cases]
            if isinstance(self.answer, Exception):
                raise self.answer
            return {"cases": [c["no"] for c in cases], **self.answer}

    fake = Fake()
    monkeypatch.setattr(drafting, "call_openai", fake)
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    return fake


def submit(mkt, agent_http, text, title="새봄 녹즙", **kw) -> str:
    """적합 판정까지 → 법무 검토 건 ID."""
    review_id, run_id = new_review(mkt, title, text=text, **kw)
    body = report("SUITABLE", [finding("SUITABLE", text, sources=[LAW])])
    assert complete(agent_http, run_id, review_id, report=body).status_code == 200
    return mkt.get(f"{API}/reviews?view=SENT").json()["items"][0]["submissionId"]


def make_case(mkt, legal, agent_http, text="면역력을 높여 주는 한 잔", title="새봄 녹즙", opinion="면역력 표현을 빼 주세요.", **kw) -> str:
    sid = submit(mkt, agent_http, text, title, **kw)
    assert legal.post(f"{API}/legal-submissions/{sid}/start").status_code == 200
    assert legal.post(f"{API}/legal-submissions/{sid}/opinion", json={"reason": opinion}).status_code == 200
    return sid


@pytest.fixture
def two_cases(mkt, legal, agent_http, gpt):
    """비슷한 사례 2건. 두 번째 의견을 보내면 초안이 자동으로 생긴다."""
    return [make_case(mkt, legal, agent_http), make_case(mkt, legal, agent_http, "면역력 강화에 좋은 스틱", "골드 홍삼", "면역력 강화는 쓸 수 없습니다.")]


def body_of(made: dict, **changes) -> dict:
    return {k: made[k] for k in ("rule", "productCategory", "phrases", "lawRefs")} | changes


def drafts(legal) -> list[dict]:
    return legal.get(f"{API}/library/rules").json()["drafts"]


def draft(legal) -> dict:
    [made] = drafts(legal)
    return legal.get(f"{API}/library/rules/{made['ruleId']}").json()


def approved(legal, **changes) -> dict:
    made = draft(legal)
    r = legal.post(f"{API}/library/rules/{made['ruleId']}/approve", json=body_of(made, **changes))
    assert r.status_code == 200, r.text
    return r.json()


# ---------- 사례 모아보기 ----------


def test_cases_are_reports_with_sent_opinions(mkt, legal, agent_http):
    sid = make_case(mkt, legal, agent_http)
    submit(mkt, agent_http, "의견을 아직 안 보낸 문구", "대기 건")
    got = legal.get(f"{API}/library/cases").json()
    assert got["total"] == 1
    item = got["items"][0]
    assert (item["submissionId"], item["title"], item["adTexts"], item["opinion"]) == (sid, "새봄 녹즙", ["면역력을 높여 주는 한 잔"], "면역력 표현을 빼 주세요.")
    assert item["rules"] == []


def test_case_filters_and_paging(two_cases, legal):
    def ids(**params):
        r = legal.get(f"{API}/library/cases", params=params).json()
        return [i["submissionId"] for i in r["items"]], r["total"]

    assert ids() == (two_cases[::-1], 2)
    assert ids(q="스틱") == ([two_cases[1]], 1)  # 문구
    assert ids(q="빼 주세요") == ([two_cases[0]], 1)  # 의견
    assert ids(q="%") == ([], 0)
    assert ids(category="HEALTH_FUNCTIONAL_FOOD") == ([], 0)
    assert ids(days=7)[1] == 2
    assert ids(limit=1, offset=1) == ([two_cases[0]], 2)


def test_linked_filter_follows_drafts_drops_and_hits(two_cases, mkt, legal, agent_http):
    def count(linked):
        return legal.get(f"{API}/library/cases", params={"linked": linked}).json()["total"]

    made = draft(legal)
    assert (count("NONE"), count("LINKED")) == (0, 2)
    assert legal.get(f"{API}/library/cases").json()["items"][0]["rules"] == [{"ruleId": made["ruleId"], "code": None, "status": "DRAFT", "rule": GOOD["rule"]}]
    rule = approved(legal)
    hit = make_case(mkt, legal, agent_http, "면역력 강화 스프", "단호박 스프")
    got = legal.get(f"{API}/library/cases").json()["items"][0]
    assert (got["submissionId"], [r["code"] for r in got["rules"]]) == (hit, [rule["code"]])  # 규칙에 걸린 사례도 연결된다
    assert drafts(legal) == []  # 이미 있는 규칙에 걸린 사례로는 초안을 만들지 않는다


# ---------- 외부로 보내는 내용 ----------


def test_only_masked_similar_cases_are_sent(mkt, legal, agent_http, gpt):
    ids = [
        make_case(mkt, legal, agent_http, "새봄이 만든 면역력을 높여 주는 녹즙", "새봄 녹즙", "담당자 홍길동 010-1234-5678. 새 봄 제품의 면역력 표현을 빼 주세요."),
        make_case(mkt, legal, agent_http, "고소한 치즈가 길게", "치즈스틱", "1등이라는 근거가 없습니다."),
    ]
    assert gpt.sent == []  # 비슷한 사례가 없으면 아무것도 보내지 않는다
    ids.append(make_case(mkt, legal, agent_http, "면역력 강화", "골드 스틱", "면역력 강화는 쓸 수 없습니다."))
    [sent] = gpt.sent
    out = json.dumps(sent, ensure_ascii=False)
    for secret in ("새봄", "새 봄", "골드", "치즈", "홍길동", "010-1234-5678", "마케팅A", "법무A", *ids):
        assert secret not in out
    assert "면역력을 높여 주는" in out and set(sent[0]) == {"no", "category", "adText", "opinion", "lawRefs"}
    made = draft(legal)
    assert made["status"] == "DRAFT" and made["productCategory"] == "GENERAL_FOOD"
    assert [c["submissionId"] for c in made["cases"]] == [ids[2], ids[0]]


def test_topic_words_in_the_title_are_kept():
    cases = [DraftCase("면역력 음료", "GENERAL_FOOD", [], ["면역력 강화"], "안 됩니다", []), DraftCase("골드 스틱", "GENERAL_FOOD", [], ["면역력 쑥쑥"], "빼 주세요", [])]
    assert [c["adText"] for c in outgoing_cases(cases)] == ["면역력 강화", "면역력 쑥쑥"]


def test_nothing_is_sent_when_masking_is_unavailable(mkt, legal, agent_http, gpt, monkeypatch):
    def broken():
        raise FileNotFoundError

    monkeypatch.setattr(drafting, "_personal_info_masker", broken)
    make_case(mkt, legal, agent_http)
    make_case(mkt, legal, agent_http, "면역력 강화", "골드 스틱")
    assert draft(legal)["status"] == "FAILED"
    assert gpt.sent == []


def test_draft_drops_invented_laws_and_rejects_bad_answers(gpt):
    cases = [DraftCase("가나", "GENERAL_FOOD", [], ["면역력 강화"], "안 됩니다", ["식품표시광고법 제8조 제1항"]), DraftCase("다라", "HEALTH_FUNCTIONAL_FOOD", [], ["면역"], "안 됩니다", []),
             DraftCase("마바", "GENERAL_FOOD", [], ["1위"], "안 됩니다", ["약사법 제99조"])]  # fmt: skip
    gpt.answer = GOOD | {"cases": [1, 2, 9], "lawRefs": ["식품표시광고법 제8조제1항", "약사법 제99조"], "phrases": ["면역력 강화", "면역력 강화", "약", "[제품명] 강화"]}
    made = make_draft(cases)
    assert (made.law_refs, made.phrases, made.product_category, made.used) == (["식품표시광고법 제8조제1항"], ["면역력 강화"], None, [0, 1])
    for bad in (GOOD | {"phrases": []}, GOOD | {"rule": ""}, GOOD | {"rule": "[제품명]을 쓰지 않는다"}, GOOD | {"phrases": None}, GOOD | {"cases": None}):
        gpt.answer = bad
        with pytest.raises(DraftFailed, match="BAD_FORMAT"):
            make_draft(cases)
    for few in ([], [1], [7, 8]):
        gpt.answer = GOOD | {"cases": few}
        with pytest.raises(NoCommonReason):
            make_draft(cases)


# ---------- 초안 자동 만들기 ----------


def test_similar_cases_share_words_of_the_opinion():
    def case(ad, opinion, title="가나"):
        return DraftCase(title, "GENERAL_FOOD", [], [ad], opinion, [])

    new = case("더부룩함 없는", "소화 개선 효능으로 읽힐 수 있습니다. 식감 표현으로 바꿔 주세요.")
    others = [
        case("하루 한 포로 면역력 강화", "건강기능식품으로 오인할 수 있어 빼 주세요."),
        case("먹고 나면 가벼워지는", "체중·소화 효과로 오해할 수 있어 수정이 필요합니다."),
        case("더부룩한 속에", "소화가 잘되는 것처럼 보입니다."),
    ]
    assert similar_to(new, others, 9) == [2, 1]
    assert similar_to(new, others, 1) == [2]


@pytest.mark.parametrize(("opinion", "fine"), [
    ("맛과 모양 설명이라 문제없습니다.", True), ("문제 될 것이 없습니다.", True), ("이상 없습니다", True),
    ("최종 이상 없음", True), ("문제가 되지 않습니다.", True), ("수정할 필요 없습니다.", True), ("좋습니다. 진행하시죠.", True), ("적합하다고 생각합니다", True),
    ("법무 검토 결과 식품 광고 문구로 사용 가능합니다.", True), ("법무 검토 결과 식품광고로 사용 가능.", True), ("아~주 잘했네요!!", True), ("네 알게습니다", True),
    ("앞 문장은 문제없지만 ‘면역’은 빼 주세요.", False), ("면역 표현은 쓸 수 없습니다.", False),
    ("좋습니다. 다만 ‘면역력’은 빼 주세요.", False), ("부적합합니다.", False), ("적합하지 않습니다.", False), ("‘면역력’은 없는 게 좋습니다.", False),
    ("‘속 편한’은 소화에 도움이 되는 것처럼 읽힙니다.", False), ("사용 가능하지 않습니다.", False), ("면역 기능으로 오해할 수 있습니다.", False), ("면역 표현입니다.", False),
])  # fmt: skip
def test_fine_opinions(opinion, fine):
    assert is_fine(opinion) is fine


def test_draft_appears_only_when_similar_opinions_gather(mkt, legal, agent_http, gpt):
    make_case(mkt, legal, agent_http)
    submit(mkt, agent_http, "면역력 강화", "의견 전")
    make_case(mkt, legal, agent_http, "면역력 가득한 맛", "문제없는 건", "면역력은 원료 이름이라 문제없습니다.")
    make_case(mkt, legal, agent_http, "면역력 가득한 스프", "좋다는 건", "면역력 표현도 사용 가능합니다.")
    assert drafts(legal) == [] and gpt.sent == []
    make_case(mkt, legal, agent_http, "면역력 강화", "골드 스틱")
    assert [(d["status"], sorted(d["caseTitles"])) for d in drafts(legal)] == [("DRAFT", ["골드 스틱", "새봄 녹즙"])]


def test_draft_shows_on_the_report_and_notifies_legal(mkt, legal, agent_http, gpt):
    first = make_case(mkt, legal, agent_http)
    assert legal.get(f"{API}/legal-submissions/{first}").json()["ruleDraft"] is None  # 한 건으로는 안 만든다
    second = make_case(mkt, legal, agent_http, "면역력 강화에 좋은 스틱", "골드 홍삼", "면역력 강화는 쓸 수 없습니다.")
    [made] = drafts(legal)
    for sid in (first, second):  # 초안에 쓴 두 건 보고서에 모두 보인다
        assert legal.get(f"{API}/legal-submissions/{sid}").json()["ruleDraft"] == {"ruleId": made["ruleId"], "code": None, "status": "DRAFT"}
    notes = [n for n in legal.get(f"{API}/notifications").json()["items"] if n["type"] == "RULE_DRAFT_READY"]
    assert len(notes) == 1 and notes[0]["target"] == second and "골드 홍삼" in notes[0]["message"]
    assert not [n for n in mkt.get(f"{API}/notifications").json()["items"] if n["type"] == "RULE_DRAFT_READY"]
    approved(legal)
    assert legal.get(f"{API}/legal-submissions/{first}").json()["ruleDraft"]["code"] == "R-1"


def test_no_draft_without_api_key(two_cases, legal, gpt, monkeypatch, db):
    monkeypatch.setattr(settings, "openai_api_key", "")
    before = len(gpt.sent)
    rules.auto_draft(two_cases[0])
    assert len(gpt.sent) == before


def test_unrelated_cases_are_released(mkt, legal, agent_http, gpt):
    gpt.answer = GOOD | {"cases": []}
    make_case(mkt, legal, agent_http)
    make_case(mkt, legal, agent_http, "면역력 강화", "골드 스틱")
    assert drafts(legal) == [] and len(gpt.sent) == 1
    gpt.answer = GOOD | {"cases": [1, 3]}  # 3건을 보냈는데 2건만 이유가 같다
    third = make_case(mkt, legal, agent_http, "면역력 쑥쑥", "셋째 건")
    made = draft(legal)
    assert len(gpt.sent[1]) == 3 and [c["title"] for c in made["cases"]] == ["셋째 건", "새봄 녹즙"]
    rules.auto_draft(third)  # 같은 요청이 다시 와도 하나만 있다
    assert len(drafts(legal)) == 1


def test_dropped_cases_are_not_drafted_again(two_cases, mkt, legal, agent_http, gpt):
    made = draft(legal)
    assert legal.post(f"{API}/library/rules/{made['ruleId']}/drop", json={"reason": "겹침"}).status_code == 204
    assert legal.get(f"{API}/library/rules/{made['ruleId']}").status_code == 404
    assert legal.get(f"{API}/library/cases", params={"linked": "NONE"}).json()["total"] == 2
    make_case(mkt, legal, agent_http, "면역력 쑥쑥", "셋째 건")
    assert drafts(legal) == [] and len(gpt.sent) == 1


def test_opinion_is_sent_even_if_drafting_breaks(mkt, legal, agent_http, gpt, monkeypatch):
    def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(rules, "pick_similar", broken)
    make_case(mkt, legal, agent_http)  # 안에서 200인지 확인한다
    assert drafts(legal) == []


def test_failed_draft_can_be_retried(mkt, legal, agent_http, gpt, db):
    gpt.answer = DraftFailed("TIMEOUT")
    make_case(mkt, legal, agent_http)
    make_case(mkt, legal, agent_http, "면역력 강화", "골드 홍삼")
    made = draft(legal)
    assert made["status"] == "FAILED"
    gpt.answer = GOOD
    assert legal.post(f"{API}/library/rules/{made['ruleId']}/retry").status_code == 202
    assert draft(legal)["status"] == "DRAFT"
    assert legal.post(f"{API}/library/rules/{made['ruleId']}/retry").status_code == 409
    assert db.scalar(select(CompanyRule.error_code)) is None


def test_stuck_draft_becomes_failed_and_late_result_is_ignored(mkt, legal, agent_http, gpt, db, monkeypatch):
    run = rules.run_draft
    monkeypatch.setattr(rules, "run_draft", lambda *_: None)  # 서버가 꺼져 끝나지 못한 경우
    make_case(mkt, legal, agent_http)
    make_case(mkt, legal, agent_http, "면역력 강화", "골드 홍삼")
    rule_id = draft(legal)["ruleId"]
    rule = db.get(CompanyRule, rule_id)
    rule.updated_at = utcnow() - timedelta(hours=1)
    db.commit()
    assert draft(legal)["status"] == "FAILED"
    assert legal.post(f"{API}/library/rules/{rule_id}/retry").json()["status"] == "MAKING"
    run(rule_id, 1)  # 첫 회차의 늦은 결과
    assert draft(legal)["status"] == "MAKING"
    run(rule_id, 2)
    assert draft(legal)["status"] == "DRAFT"


def test_law_is_found_by_name_and_number(legal, mkt, db):
    db.add(LawProvision(id="law:x", document_id="law", doc_title="식품 등의 표시ㆍ광고에 관한 법률", doc_kind="LAW", ref="제8조제1항제1호", heading="", text="1.", search_text="1.", depth=2, seq=1, group_id="law:g"))
    db.commit()
    url = f"{API}/library/laws/find"
    assert legal.get(url, params={"ref": "식품 등의 표시·광고에 관한 법률 제8조 제1항 제1호"}).json() == {"provisionId": "law:x"}
    assert legal.get(url, params={"ref": "약사법 제99조"}).status_code == 404
    # 12/31: 마케팅도 보고서에서 법령 원문 팝업을 연다 (조문 검색 목록 /laws는 법무만, test_library 참고)
    assert mkt.get(url, params={"ref": "식품 등의 표시·광고에 관한 법률 제8조 제1항 제1호"}).json() == {"provisionId": "law:x"}
    assert mkt.get(url, params={"ref": "약사법 제99조"}).status_code == 404


# ---------- 승인·고치기·끄기 ----------


def test_approve_with_edits_then_edit_and_turn_off(two_cases, legal, gpt):
    rule = approved(legal, rule="면역 표현 금지", productCategory=None)
    assert (rule["code"], rule["status"], rule["rule"], rule["productCategory"]) == ("R-1", "ACTIVE", "면역 표현 금지", None)
    url = f"{API}/library/rules/{rule['ruleId']}"
    assert legal.post(f"{url}/approve", json=body_of(rule)).status_code == 409
    assert legal.post(f"{url}/drop", json={}).status_code == 409
    assert legal.patch(url, json=body_of(rule, phrases=["면역"])).json()["phrases"] == ["면역"]
    assert legal.patch(url, json=body_of(rule, phrases=[])).status_code == 422
    assert legal.patch(url, json=body_of(rule, phrases=["면"])).status_code == 422
    assert legal.post(f"{url}/enabled", json={"enabled": False}).json()["status"] == "OFF"
    assert [r["status"] for r in legal.get(f"{API}/library/rules").json()["rules"]] == ["OFF"]
    assert legal.get(url).json()["approvedBy"]["name"] == "법무A"


def test_rules_in_use_are_readable_by_marketing_too(two_cases, mkt, legal, admin, client, gpt):
    url = f"{API}/library/rules-in-use"
    assert mkt.get(url).json() == {"rules": []}  # 승인 전 초안은 안 보인다
    rule = approved(legal, rule="면역 표현 금지")
    [seen] = mkt.get(url).json()["rules"]
    assert (seen["code"], seen["rule"]) == ("R-1", "면역 표현 금지")
    assert "caseTitles" not in seen and "hitCount" not in seen and "status" not in seen
    assert legal.get(url).json()["rules"] == [seen]
    legal.post(f"{API}/library/rules/{rule['ruleId']}/enabled", json={"enabled": False})
    assert mkt.get(url).json() == {"rules": []}  # 꺼진 규칙은 빠진다
    assert admin.get(url).status_code == 403 and client.get(url).status_code == 401


# ---------- 보고서 대조 ----------


@pytest.mark.parametrize(("text", "phrases", "expected"), [
    ("아침마다 면역력을 높여 주는 한 컵", ["면역력을높여"], ["면역력을 높여"]),
    ("면역력을높여", ["면역력을 높여", "면역력"], ["면역력을높여"]),  # 겹치면 긴 표현만
    ("NO. 1 제품", ["no.1"], ["NO. 1"]),
    ("11위에서 판매 1위로", ["1위"], ["1위"]),
    ("판매 11위", ["1위"], []),
    ("🍵 면역 걱정 없는 스프", ["면역 걱정"], ["면역 걱정"]),
    ("맛있는 한 컵", ["면역"], []),
])  # fmt: skip
def test_find_phrases(text, phrases, expected):
    assert [m["text"] for m in find_phrases(text, phrases)] == expected


def check_of(legal, sid):
    return legal.get(f"{API}/legal-submissions/{sid}").json()["ruleCheck"]


def test_new_suitable_report_is_checked_and_only_legal_sees_it(two_cases, mkt, legal, agent_http, gpt):
    rule = approved(legal)
    hit = submit(mkt, agent_http, "매일 면역력을 높여 주는 스프", "단호박 스프")
    miss = submit(mkt, agent_http, "따뜻한 스프", "감자 스프")
    other = submit(mkt, agent_http, "면역력을 높여", "건기식", productCategory="HEALTH_FUNCTIONAL_FOOD")
    got = check_of(legal, hit)
    assert got["status"] == "DONE"
    assert got["results"] == [{"ruleId": rule["ruleId"], "code": "R-1", "rule": rule["rule"], "lawRefs": rule["lawRefs"], "hit": True,
                               "matches": [{"phrase": "면역력을 높여", "text": "면역력을 높여"}]}]  # fmt: skip
    assert [r["hit"] for r in check_of(legal, miss)["results"]] == [False]  # 안 걸린 규칙도 보인다
    assert check_of(legal, other)["results"] == []  # 다른 분류의 규칙은 대조하지 않는다

    codes = {i["submissionId"]: i["ruleCodes"] for i in legal.get(f"{API}/legal-submissions").json()["items"]}
    assert (codes[hit], codes[miss], codes[two_cases[0]]) == (["R-1"], [], [])
    detail = legal.get(f"{API}/library/rules/{rule['ruleId']}").json()
    assert detail["hits"]["total"] == 1 and detail["hits"]["items"][0]["matchedTexts"] == ["면역력을 높여"]
    assert legal.get(f"{API}/library/rules").json()["rules"][0]["hitCount"] == 1

    review = mkt.get(f"{API}/reviews?view=SENT").json()["items"]
    review_id = next(i["reviewId"] for i in review if i["submissionId"] == hit)
    for shown in (review, mkt.get(f"{API}/reviews/{review_id}").json(), mkt.get(f"{API}/reviews/{review_id}/versions").json()):
        assert not {"ruleCheck", "ruleCodes", "R-1"} & set(json.dumps(shown).replace('"', " ").split())


def test_past_result_stays_when_rule_changes(two_cases, mkt, legal, agent_http, gpt):
    rule = approved(legal)
    sid = submit(mkt, agent_http, "면역력을 높여")
    before = check_of(legal, sid)
    legal.post(f"{API}/library/rules/{rule['ruleId']}/enabled", json={"enabled": False})
    assert check_of(legal, sid) == before
    assert legal.post(f"{API}/legal-submissions/{sid}/rule-check").json() == before
    assert check_of(legal, submit(mkt, agent_http, "면역력을 높여", "다음 건"))["results"] == []


def test_check_failure_does_not_block_the_report(two_cases, mkt, legal, agent_http, gpt, monkeypatch, db):
    approved(legal)

    def broken(*_):
        raise RuntimeError

    with monkeypatch.context() as m:
        m.setattr("app.library.rule_check.check_text", broken)
        sid = submit(mkt, agent_http, "면역력을 높여")
    assert check_of(legal, sid) == {"status": "FAILED", "results": []}
    assert legal.post(f"{API}/legal-submissions/{sid}/rule-check").json()["results"][0]["hit"] is True
    # 기능이 생기기 전에 접수된 건은 기록이 없다
    db.delete(db.get(RuleCheck, sid))
    db.commit()
    assert check_of(legal, sid) is None
    assert legal.post(f"{API}/legal-submissions/{sid}/rule-check").json()["status"] == "DONE"


def test_unsuitable_report_is_not_checked(two_cases, mkt, legal, agent_http, gpt, db):
    approved(legal)
    before = db.query(RuleCheck).count()
    review_id, run_id = new_review(mkt)
    finish(agent_http, run_id, review_id, "UNSUITABLE")
    assert db.query(RuleCheck).count() == before


def test_only_legal_can_use_cases_and_rules(two_cases, mkt, admin, client, legal, gpt):
    rule = draft(legal)
    url = f"{API}/library/rules/{rule['ruleId']}"
    for who, code in ((mkt, 403), (admin, 403), (client, 401)):
        calls = [who.get(f"{API}/library/cases"), who.get(f"{API}/library/rules"), who.get(url),
                 who.post(f"{url}/approve", json=body_of(rule)), who.patch(url, json=body_of(rule)), who.post(f"{url}/retry"),
                 who.post(f"{url}/drop", json={}), who.post(f"{url}/enabled", json={"enabled": False}),
                 who.post(f"{API}/legal-submissions/{two_cases[0]}/rule-check")]  # fmt: skip
        assert {r.status_code for r in calls} == {code}

