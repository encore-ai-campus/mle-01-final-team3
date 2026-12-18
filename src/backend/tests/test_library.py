"""자료실 (법무만): 법령 사본 넣기(지문 비교)·법령 검색·사례 묶음 → 사내 검토 규칙 → 학습 자료 엑셀."""

import csv
import io
import json
import zipfile

import pytest

from app.library.laws import LawFiles, sync_laws
from tests.helpers import API, complete, new_review, report

FLAG = {"rule": "CODE_NOT_IN_CITED_LAW", "message": "근거 조문을 찾지 못했습니다.", "evidenceIds": []}
DECREE = "dec0000000000001"
LAW_DOC = "law0000000000001"
OLD_DOC = "old0000000000001"

CHUNKS = [
    {"document_id": LAW_DOC, "chunk_id": f"{LAW_DOC}:PG001:S0001", "chunk_type": "guide", "text": "머리말 [시행 2026.1.1.]"},
    {"document_id": LAW_DOC, "chunk_id": f"{LAW_DOC}:A008", "chunk_type": "article", "article": 8,
     "text": "제8조(부당한 표시 또는 광고행위의 금지)"},
    {"document_id": LAW_DOC, "chunk_id": f"{LAW_DOC}:A008:P001", "parent_id": f"{LAW_DOC}:A008", "chunk_type": "paragraph",
     "article": 8, "paragraph": 1, "text": "① 누구든지 다음 각 호의 표시 또는 광고를 하여서는 아니 된다."},
    {"document_id": LAW_DOC, "chunk_id": f"{LAW_DOC}:A008:P001:I001", "parent_id": f"{LAW_DOC}:A008:P001", "chunk_type": "item",
     "article": 8, "paragraph": 1, "item": 1, "text": "1. 질병의 예방ㆍ치료에 효능이 있는 것으로 인식할 우려가 있는 표시 또는 광고"},
    {"document_id": DECREE, "chunk_id": f"{DECREE}:B001", "chunk_type": "appendix", "table_role": "parent",
     "text": "부당한 표시 또는 광고의 내용(제3조제1항 관련)\n■ 별표 1"},
    {"document_id": DECREE, "chunk_id": f"{DECREE}:B001:R010", "parent_id": f"{DECREE}:B001", "chunk_type": "appendix",
     "table_role": "row", "annex_no": 1, "annex_item": "5", "annex_subitem": "다",
     "text": "다. 각종 감사장 또는 체험기 등을 이용하거나 \"주문쇄도\" 표현으로 소비자를 현혹하는 표         \n  시ㆍ광고"},
    {"document_id": DECREE, "chunk_id": f"{DECREE}:B001:R011", "parent_id": f"{DECREE}:B001", "chunk_type": "appendix",
     "table_role": "row", "annex_no": 1, "annex_item": "1", "annex_subitem": "다",
     "text": "다. 질병의 특징적인 징후 또는 증상에 예방ㆍ치료 효과가 있다는 내용의 표시ㆍ광고"},
    {"document_id": OLD_DOC, "chunk_id": f"{OLD_DOC}:A001", "chunk_type": "article", "article": 1, "text": "제1조(목적) 예방 효과 옛 조문"},
    {"document_id": "case000000000001", "chunk_id": "case000000000001:C1", "chunk_type": "case", "text": "예방 효과 위반 사례"},
]  # fmt: skip


def write_law_files(tmp_path, chunks=CHUNKS) -> LawFiles:
    (tmp_path / "data_chunking").mkdir(exist_ok=True)
    files = LawFiles(tmp_path / "data_chunking" / "text_chunks.jsonl", tmp_path / "document_registry.csv", tmp_path / "document_status.csv")
    files.chunks.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks), encoding="utf-8")
    titles = {LAW_DOC: "식품 등의 표시ㆍ광고에 관한 법률", DECREE: "식품 등의 표시ㆍ광고에 관한 법률 시행령",
              OLD_DOC: "옛 고시", "case000000000001": "위반사례"}  # fmt: skip
    status = {LAW_DOC: "current", DECREE: "current", OLD_DOC: "past", "case000000000001": "current"}
    with files.registry.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["document_id", "title"])
        w.writerows(titles.items())
    with files.status.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["document_id", "status"])
        w.writerows(status.items())
    return files


@pytest.fixture
def laws(tmp_path) -> LawFiles:
    files = write_law_files(tmp_path)
    assert sync_laws(files) == "LOADED"
    return files


def flagged_submission(mkt, agent_http, legal, title="속 편한 요거트 광고", text="아침마다 속 편한 요거트") -> str:
    """"법무 검토 필요" 표시가 붙은 적합 보고서 → 법무 검토함에 자동 접수된 건의 submissionId."""
    rev, run = new_review(mkt, title=title, text=text)
    assert complete(agent_http, run, rev, report=report("SUITABLE", legalCheckFlags=[FLAG])).status_code == 200
    items = legal.get(f"{API}/legal-submissions").json()["items"]
    return next(i["submissionId"] for i in items if i["reviewId"] == rev)


def search(c, q, **params):
    r = c.get(f"{API}/library/laws", params={"q": q, **params})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- 법령 사본 넣기 ----------


def test_sync_compares_fingerprint(tmp_path, legal):
    files = write_law_files(tmp_path)
    assert sync_laws(files) == "LOADED"
    assert sync_laws(files) == "UNCHANGED"
    assert sync_laws(files, force=True) == "LOADED"
    write_law_files(tmp_path, CHUNKS[:4])  # 파일이 바뀌면 다시 넣는다
    assert sync_laws(files) == "LOADED"
    assert search(legal, "주문쇄도")["total"] == 0
    files.chunks.unlink()
    assert sync_laws(files) == "MISSING"
    assert search(legal, "질병")["total"] == 1  # 파일이 없으면 예전 사본 그대로


def test_only_current_law_text_is_loaded(laws, legal):
    body = search(legal, "예방")
    assert {i["docTitle"] for i in body["items"]} == {"식품 등의 표시ㆍ광고에 관한 법률", "식품 등의 표시ㆍ광고에 관한 법률 시행령"}
    assert search(legal, "머리말")["total"] == 0  # 법률의 머리말(guide)·과거 고시·사례집은 빠진다


# ---------- 법령 검색·원문 ----------


def test_search_words_refs_and_kind(laws, legal):
    hit = search(legal, "제5호 다목")["items"]
    assert [(i["ref"], i["heading"], i["docKind"]) for i in hit] == [("별표 1 제5호 다목", "부당한 표시 또는 광고의 내용(제3조제1항 관련)", "DECREE")]
    assert "표시ㆍ광고" in hit[0]["text"]  # 별표의 줄바꿈 자국을 붙였다
    body = search(legal, "예방 치료")
    assert body["total"] == 2
    assert [i["docKind"] for i in search(legal, "예방", kind="LAW")["items"]] == ["LAW"]
    assert search(legal, "100%")["total"] == 0  # %는 글자 그대로 찾는다
    assert legal.get(f"{API}/library/laws", params={"q": " "}).status_code == 422


def test_law_popup_shows_whole_article_and_toc(laws, legal):
    pid = search(legal, "질병", kind="LAW")["items"][0]["provisionId"]
    body = legal.get(f"{API}/library/laws/{pid}").json()
    assert [g["ref"] for g in body["group"]] == ["제8조", "제8조제1항", "제8조제1항제1호"]
    assert [g["depth"] for g in body["group"]] == [0, 1, 2]
    assert [t["ref"] for t in body["toc"]] == ["제8조"]
    assert legal.get(f"{API}/library/laws/none").status_code == 404


def test_library_is_legal_only(laws, mkt, admin):
    for c in (mkt, admin):
        assert c.get(f"{API}/library/laws", params={"q": "질병"}).status_code == 403
        assert c.get(f"{API}/library/rules").status_code == 403


# ---------- 사례 묶음 → 규칙 ----------


def test_bundle_to_rule_flow(laws, mkt, legal, legal_b, agent_http):
    s1 = flagged_submission(mkt, agent_http, legal)
    s2 = flagged_submission(mkt, agent_http, legal, title="단호박 죽", text="속이 편안해지는 아침 죽")
    plain_rev, plain_run = new_review(mkt, title="표시 없는 건")
    complete(agent_http, plain_run, plain_rev, report=report("SUITABLE"))  # 표시가 없으면 사례가 아니다

    cases = legal.get(f"{API}/library/cases").json()["items"]
    assert {c["submissionId"] for c in cases} == {s1, s2}
    assert cases[0]["flagMessages"] == [FLAG["message"]]
    assert [c["submissionId"] for c in legal.get(f"{API}/library/cases", params={"q": "죽"}).json()["items"]] == [s2]

    r = legal.post(f"{API}/library/bundles", json={"name": "‘속 편한’", "note": "소화 표현", "submissionIds": [s1]})
    assert r.status_code == 201, r.text
    b = r.json()
    bid = b["bundleId"]
    assert (b["name"], b["status"], b["caseCount"], b["inTraining"]) == ("속 편한", "DRAFTING", 1, True)
    assert b["events"][0]["action"] == "CREATED"
    assert legal.post(f"{API}/library/bundles", json={"name": "속 편한", "submissionIds": [s2]}).json()["error"]["code"] == "DUPLICATE_NAME"
    assert legal.post(f"{API}/library/bundles", json={"name": "다른 묶음", "submissionIds": [s1]}).json()["error"]["code"] == "ALREADY_BUNDLED"
    assert legal.post(f"{API}/library/bundles", json={"name": "없는 건", "submissionIds": ["sub_none"]}).status_code == 404
    assert [c["submissionId"] for c in legal.get(f"{API}/library/cases").json()["items"]] == [s2]

    # 사례 더 넣기 → 빼기 → 다시 넣기
    assert legal_b.post(f"{API}/library/bundles/{bid}/cases", json={"submissionIds": [s2]}).json()["caseCount"] == 2
    assert legal.delete(f"{API}/library/bundles/{bid}/cases/{s2}").json()["caseCount"] == 1
    assert [c["submissionId"] for c in legal.get(f"{API}/library/cases").json()["items"]] == [s2]
    legal.post(f"{API}/library/bundles/{bid}/cases", json={"submissionIds": [s2]})

    # 근거 조문: 법령 원문 팝업에서 추가, 같은 조문은 409
    pid = search(legal, "제1호 다목")["items"][0]["provisionId"]
    assert legal.post(f"{API}/library/bundles/{bid}/provisions", json={"provisionId": pid}).status_code == 200
    assert legal.post(f"{API}/library/bundles/{bid}/provisions", json={"provisionId": pid}).json()["error"]["code"] == "ALREADY_ADDED"
    hit = search(legal, "제1호 다목")["items"][0]
    assert hit["rules"] == [{"bundleId": bid, "title": "‘속 편한’ 사례 묶음", "status": "DRAFTING"}]

    # 임시 저장 → 빈칸으로 등록하면 422 (적은 내용은 남는다)
    saved = legal.patch(f"{API}/library/bundles/{bid}", json={"expression": "속 편한", "result": "NEEDS_FIX"}).json()
    assert (saved["expression"], saved["meaning"], saved["result"]) == ("속 편한", None, "NEEDS_FIX")
    r = legal.post(f"{API}/library/bundles/{bid}/register", json={"meaning": "소화 증상을 개선하는 효과"})
    assert r.status_code == 422
    assert [f["field"] for f in r.json()["error"]["fieldErrors"]] == ["reason"]
    assert legal.get(f"{API}/library/bundles/{bid}").json()["meaning"] == "소화 증상을 개선하는 효과"
    bad = legal.patch(f"{API}/library/bundles/{bid}", json={"result": "SUITABLE"})
    assert bad.status_code == 422  # 사내 규칙은 법보다 엄격하게만: '적합'은 없다

    r = legal.post(f"{API}/library/bundles/{bid}/register", json={"reason": "더부룩함이 나아진다는 뜻으로 읽힙니다."})
    assert r.status_code == 200, r.text
    rule = r.json()
    assert rule["status"] == "REGISTERED" and rule["registeredBy"]["name"] == "법무A"
    assert rule["title"] == "‘속 편한’은(는) 소화 증상을 개선하는 효과(으)로 봅니다"
    assert rule["interpretation"] == "‘속 편한’은(는) 소화 증상을 개선하는 효과(으)로 해석될 필요가 있다."
    assert rule["provisions"][0]["ref"] == "별표 1 제1호 다목"
    assert [e["action"] for e in rule["events"]][:1] == ["REGISTERED"]

    # 등록 후에는 바꿀 수 없다
    for call in (
        lambda: legal.patch(f"{API}/library/bundles/{bid}", json={"meaning": "x"}),
        lambda: legal.delete(f"{API}/library/bundles/{bid}/cases/{s1}"),
        lambda: legal.post(f"{API}/library/bundles/{bid}/register", json={}),
    ):
        assert call().status_code == 409

    rules = legal.get(f"{API}/library/rules").json()
    assert rules["trainingCount"] == 1 and rules["items"][0]["caseCount"] == 2
    bundles = legal.get(f"{API}/library/bundles", params={"status": "REGISTERED"}).json()["items"]
    assert [x["bundleId"] for x in bundles] == [bid]


def test_training_toggle_and_excel(laws, mkt, legal, agent_http):
    sid = flagged_submission(mkt, agent_http, legal)
    bid = legal.post(f"{API}/library/bundles", json={"name": "방부제 무첨가", "submissionIds": [sid]}).json()["bundleId"]
    pid = search(legal, "주문쇄도")["items"][0]["provisionId"]
    assert legal.patch(f"{API}/library/rules/{bid}", json={"inTraining": False}).status_code == 409  # 등록 전
    body = {"expression": "방부제 무첨가", "meaning": "쓰지 않는 표현", "reason": "다른 제품에는 들어 있는 것처럼 읽힙니다.",
            "result": "UNSUITABLE", "provisionIds": [pid]}  # fmt: skip
    assert legal.post(f"{API}/library/bundles/{bid}/register", json=body).status_code == 200

    r = legal.get(f"{API}/library/rules/training.xlsx")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert "attachment;" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        strings = z.read("xl/sharedStrings.xml").decode()
    for expected in ("‘방부제 무첨가’은(는) 쓰지 않는 표현(으)로 봅니다", "부적합", "별표 1 제5호 다목", "아침마다 속 편한 요거트", "법무A"):
        assert expected in strings

    off = legal.patch(f"{API}/library/rules/{bid}", json={"inTraining": False}).json()
    assert off["inTraining"] is False and off["events"][0]["action"] == "TRAINING_OFF"
    assert legal.get(f"{API}/library/rules").json()["trainingCount"] == 0
    assert legal.get(f"{API}/library/rules/training.xlsx").json()["error"]["code"] == "NO_TRAINING_RULES"


def test_saved_provision_survives_law_reload(tmp_path, laws, mkt, legal, agent_http):
    sid = flagged_submission(mkt, agent_http, legal)
    pid = search(legal, "주문쇄도")["items"][0]["provisionId"]
    bid = legal.post(f"{API}/library/bundles", json={"name": "주문 쇄도", "submissionIds": [sid]}).json()["bundleId"]
    legal.patch(f"{API}/library/bundles/{bid}", json={"provisionIds": [pid]})
    write_law_files(tmp_path, CHUNKS[:4])  # 그 조문이 빠진 새 법령 파일
    assert sync_laws(laws) == "LOADED"
    kept = legal.patch(f"{API}/library/bundles/{bid}", json={"provisionIds": [pid]})
    assert kept.status_code == 200 and kept.json()["provisions"][0]["ref"] == "별표 1 제5호 다목"
    r = legal.patch(f"{API}/library/bundles/{bid}", json={"provisionIds": [pid, "없는조문"]})
    assert r.status_code == 422
