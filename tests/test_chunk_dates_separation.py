"""청킹 규칙 합의서 13절: 본문과 날짜를 따로 관리한다.

날짜(청크 날짜 파일, 문서 상태 파일)만 바뀌면 본문 지문·body-v1 색인·BM25 캐시는 그대로이고,
검색할 때 읽는 날짜만 바뀌어야 한다. 본문이 바뀌면 색인을 거부해야 한다.
"""
import csv
import json

import pytest

from conftest import FakeEmbedder

DATE_FIELDS = ["chunk_id", "effective_from", "effective_to", "validity_verified", "basis", "note", "evidence_url"]
IN_FORCE = {"date_policy": "IN_FORCE"}


def write_chunks(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def write_dates(path, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, DATE_FIELDS)
        writer.writeheader()
        writer.writerows({"validity_verified": "True", "basis": "manual:test", "note": "", "evidence_url": "", **r}
                         for r in rows)


@pytest.fixture
def corpus(tmp_path):
    rows = [{"document_id": "z", "chunk_id": f"z:{i}", "chunk_type": "item", "text": text,
             "source_path": "data/data_parsing/law/z.json", "source_span": f"제{i}조", "source_page": 1}
            for i, text in ((1, "광고 표시 법령"), (2, "2027년부터 바뀌는 광고 기준"))]
    chunk_path = tmp_path / "text_chunks.jsonl"
    write_chunks(chunk_path, rows)
    registry = tmp_path / "registry.csv"
    registry.write_text("document_id,title,version,source_path\nz,법,v1,data/data_parsing/law/z.json\n", encoding="utf-8")
    status = tmp_path / "status.csv"
    status.write_text("document_id,status,effective_from,effective_to,validity_verified\n"
                      "z,current,2020-01-01,,True\n", encoding="utf-8")
    return {"rows": rows, "chunk_path": chunk_path, "registry_path": registry, "status_path": status,
            "dates_path": tmp_path / "chunk_validity_overrides.csv", "out_root": tmp_path / "indexes"}


def build(c, **kw):
    from src.retrieval.dense_index import build_dense_index
    return build_dense_index(embedder=FakeEmbedder(), chunk_path=c["chunk_path"], registry_path=c["registry_path"],
                             status_path=c["status_path"], out_root=c["out_root"], **kw)


def load(c, out):
    from src.retrieval.dense_index import DenseRetriever
    return DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=c["chunk_path"])


def test_body_sha_ignores_dates_and_key_order_but_not_text(corpus):
    from src.retrieval.corpus import corpus_body_sha256

    before = corpus_body_sha256(corpus["chunk_path"])
    dated = [dict(reversed(list(r.items()))) for r in corpus["rows"]]
    dated[1].update(effective_from="2027-01-01", validity_verified=True, validity_basis="manual:test")
    write_chunks(corpus["chunk_path"], dated)
    assert corpus_body_sha256(corpus["chunk_path"]) == before
    dated[1]["text"] = "바뀐 본문"
    write_chunks(corpus["chunk_path"], dated)
    assert corpus_body_sha256(corpus["chunk_path"]) != before


def test_dates_path_for_pairs_main_file_and_siblings(tmp_path):
    from src.retrieval import chunk_validity as CV

    assert CV.dates_path_for(CV.DEFAULT_TEXT_PATH) in (CV.OVERRIDES_PATH, None)
    other = tmp_path / "text_chunks_dated.jsonl"
    assert CV.dates_path_for(other) is None
    write_dates(tmp_path / CV.SIBLING_NAME, [])
    assert CV.dates_path_for(other) == tmp_path / CV.SIBLING_NAME


def test_load_index_chunks_overlays_date_file(corpus):
    from src.retrieval.corpus import load_index_chunks

    rows = [dict(r) for r in corpus["rows"]]
    rows[0].update(effective_from="2020-01-01", validity_verified=True, validity_basis="manual:old")  # 옛 apply 흔적
    write_chunks(corpus["chunk_path"], rows)
    write_dates(corpus["dates_path"], [{"chunk_id": "z:2", "effective_from": "2027-01-01", "effective_to": ""}])
    chunks = {c["chunk_id"]: c for c in load_index_chunks(corpus["chunk_path"])}
    assert chunks["z:2"]["effective_from"] == "2027-01-01" and chunks["z:2"]["validity_verified"] is True
    assert "effective_from" not in chunks["z:1"]           # 날짜 파일에서 빠진 행은 지운다
    raw = {c["chunk_id"]: c for c in load_index_chunks(corpus["chunk_path"], dates_path=None)}
    assert raw["z:1"]["validity_basis"] == "manual:old"    # None 이면 청크 파일 값 그대로


def test_unknown_date_row_stops_loading(corpus):
    from src.retrieval.corpus import load_index_chunks

    write_dates(corpus["dates_path"], [{"chunk_id": "z:9", "effective_from": "2027-01-01", "effective_to": ""}])
    with pytest.raises(ValueError, match="z:9"):
        load_index_chunks(corpus["chunk_path"])


def test_body_index_survives_date_changes_and_reads_them_live(corpus):
    from src.retrieval.dense_index import IDENTITY_BODY

    out = build(corpus)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["corpus"]["identity"] == IDENTITY_BODY and "-body-" in out.name
    assert load(corpus, out).scope_size("law", as_of_date="2026-12-31", **IN_FORCE) == 2

    # 청크 날짜: 시행일 전날·당일
    write_dates(corpus["dates_path"], [{"chunk_id": "z:2", "effective_from": "2027-01-01", "effective_to": ""}])
    r = load(corpus, out)
    assert r.scope_size("law", as_of_date="2026-12-31", **IN_FORCE) == 1
    assert r.scope_size("law", as_of_date="2027-01-01", **IN_FORCE) == 2
    assert r.meta["dates"]["chunk_dates_sha256"]

    # 개정 전 내용의 종료일: 종료일 당일부터 빠진다(종료일은 포함하지 않음)
    write_dates(corpus["dates_path"], [{"chunk_id": "z:1", "effective_from": "2020-01-01", "effective_to": "2027-01-01"},
                                       {"chunk_id": "z:2", "effective_from": "2027-01-01", "effective_to": ""}])
    r = load(corpus, out)
    assert [h.chunk_id for h in r.search("광고", scope="law", as_of_date="2026-12-31", **IN_FORCE)] == ["z:1"]
    assert [h.chunk_id for h in r.search("광고", scope="law", as_of_date="2027-01-01", **IN_FORCE)] == ["z:2"]

    # 문서 상태 파일이 바뀌어도 같은 색인을 쓰고, 다시 만들어도 같은 판이다.
    # 청크 날짜가 있으면 문서 기간보다 우선하므로(bm25_retriever.candidate_indices) 청크 날짜를 비우고 본다.
    write_dates(corpus["dates_path"], [])
    corpus["status_path"].write_text("document_id,status,effective_from,effective_to,validity_verified\n"
                                     "z,past,2020-01-01,2026-06-01,True\n", encoding="utf-8")
    assert load(corpus, out).scope_size("law", as_of_date="2026-12-31", **IN_FORCE) == 0
    assert build(corpus) == out


def test_body_index_rejects_changed_text(corpus):
    out = build(corpus)
    rows = [dict(r) for r in corpus["rows"]]
    rows[1]["text"] = "바뀐 본문"
    write_chunks(corpus["chunk_path"], rows)
    with pytest.raises(ValueError, match="본문"):
        load(corpus, out)
    assert build(corpus) != out


def test_file_v0_index_still_needs_the_exact_file(corpus):
    out = build(corpus, identity="file-v0")
    rows = [dict(r) for r in corpus["rows"]]
    rows[1].update(effective_from="2027-01-01", validity_verified=True, validity_basis="manual:test")
    write_chunks(corpus["chunk_path"], rows)
    with pytest.raises(ValueError, match="청크 파일과 다르다"):
        load(corpus, out)


def test_bm25_cache_is_reused_when_only_dates_change(corpus, tmp_path):
    from src.retrieval.bm25_retriever import BM25Retriever

    first = BM25Retriever.from_store(chunk_path=corpus["chunk_path"], cache_dir=tmp_path / "cache")
    assert first.meta["cache_hit"] is False
    write_dates(corpus["dates_path"], [{"chunk_id": "z:2", "effective_from": "2027-01-01", "effective_to": ""}])
    again = BM25Retriever.from_store(chunk_path=corpus["chunk_path"], cache_dir=tmp_path / "cache")
    assert again.meta["cache_hit"] is True and again.meta["body_sha256"] == first.meta["body_sha256"]
    assert {c["chunk_id"]: c for c in again.chunks}["z:2"]["effective_from"] == "2027-01-01"
