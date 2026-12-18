"""자료실 (법무만): 법령 사본 넣기(지문 비교)·법령 검색·원문 팝업."""

import csv
import json

import pytest

from app.library.laws import LawFiles, sync_laws
from tests.helpers import API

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
        assert c.get(f"{API}/library/laws/x").status_code == 403
