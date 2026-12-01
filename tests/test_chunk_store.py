"""chunk_store: 텍스트/레코드 분리, 경로 선택, 검색 색인 중복 제거, 층화 샘플."""
import json
from collections import Counter

import pytest

from src.data_chunking import chunk_store as CS


def _row(doc, cid, ctype, **extra):
    return {"document_id": doc, "chunk_id": f"{doc}:{cid}", "parent_id": None, "chunk_type": ctype,
            "text": f"{cid} text", **extra}


ROWS = [
    _row("law1", "A001", "article", article=1),
    _row("law1", "A001:P001", "paragraph", article=1, paragraph=1),
    _row("case1", "R000001", "case"),
    # I1250(제품)과 C002(원재료)가 같은 보고번호 P1 을 가진다
    _row("DOC-8E5CFCD60A", "PRODUCT:P1", "record", original_id="P1", record_id_semantics="product_report_id"),
    _row("DOC-8E5CFCD60A", "PRODUCT:P2", "record", original_id="P2", record_id_semantics="product_report_id"),
    _row("DOC-D1DABDE9E3", "PRODUCT_WITH_RAW_MATERIALS:P1", "record", original_id="P1",
         record_id_semantics="product_report_id"),
    _row("DOC-D1DABDE9E3", "PRODUCT_WITH_RAW_MATERIALS:P3", "record", original_id="P3",
         record_id_semantics="product_report_id"),
    _row("rawmat", "RAW:1", "record", original_id="1", record_id_semantics="raw_material_id"),
]


@pytest.fixture()
def store(tmp_path, monkeypatch):
    chunk_dir = tmp_path / "data" / "data_chunking"
    chunk_dir.mkdir(parents=True)
    original = chunk_dir / "structured_chunks.jsonl"
    original.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in ROWS),
                        encoding="utf-8")
    (chunk_dir / "manifest.json").write_text(json.dumps({"sha256": "orig"}), encoding="utf-8")
    monkeypatch.setattr(CS, "ROOT", tmp_path)
    monkeypatch.setattr(CS, "CHUNK_DIR", chunk_dir)
    monkeypatch.setattr(CS, "ORIGINAL_PATH", original)
    monkeypatch.setattr(CS, "TEXT_PATH", chunk_dir / "text_chunks.jsonl")
    monkeypatch.setattr(CS, "RECORDS_DIR", chunk_dir / "records")
    monkeypatch.setattr(CS, "MANIFEST_PATH", chunk_dir / "manifest.json")
    return original


def test_reads_original_before_split(store):
    assert not CS.is_split()
    assert len(list(CS.iter_chunks())) == len(ROWS)


def test_split_keeps_lines_and_records_manifest(store):
    info = CS.split(storage_base="gs://bucket/v1")
    assert info["record_count"] == len(ROWS)
    assert info["source_sha256"] == "orig"
    parts = {p["path"]: p for p in info["parts"]}
    assert parts["data/data_chunking/text_chunks.jsonl"]["record_count"] == 3
    assert parts["data/data_chunking/records/DOC-D1DABDE9E3.jsonl"]["record_count"] == 2
    assert parts["data/data_chunking/text_chunks.jsonl"]["storage_uri"] == \
        "gs://bucket/v1/data/data_chunking/text_chunks.jsonl"
    # 원본 줄을 그대로 옮겼으므로 합치면 원본과 같은 줄 집합
    original = set(store.read_text(encoding="utf-8").splitlines())
    copied = set()
    for p in parts:
        copied |= set((CS.ROOT / p).read_text(encoding="utf-8").splitlines())
    assert copied == original
    assert CS.verify_split() == []


def test_split_routing_opens_only_needed_files(store):
    CS.split()
    assert [r["chunk_id"] for r in CS.iter_chunks(chunk_types={"article", "paragraph"})] == \
        ["law1:A001", "law1:A001:P001"]
    assert CS.find_chunk("DOC-D1DABDE9E3:PRODUCT_WITH_RAW_MATERIALS:P3")["original_id"] == "P3"
    assert CS.find_chunk("case1:R000001")["chunk_type"] == "case"
    assert len(list(CS.iter_chunks(document_id="DOC-8E5CFCD60A"))) == 2
    assert CS.find_chunk("nope:X") is None


def test_retrieval_excludes_records_by_default(store):
    CS.split()
    assert {r["chunk_type"] for r in CS.iter_retrieval_chunks()} == {"article", "paragraph", "case"}


def test_retrieval_with_records_dedupes_product_report_no(store):
    CS.split()
    recs = [r for r in CS.iter_retrieval_chunks(include_records=True) if r["chunk_type"] == "record"]
    keys = Counter(CS.product_key(r) for r in recs if CS.product_key(r))
    assert keys == {"product:P1": 1, "product:P2": 1, "product:P3": 1}
    p1 = next(r for r in recs if r.get("original_id") == "P1")
    assert p1["document_id"] == "DOC-8E5CFCD60A"   # I1250 우선
    assert any(r["document_id"] == "rawmat" for r in recs)   # 제품 아닌 레코드는 그대로


def test_stratified_sample_balances_strata(store):
    CS.split()
    rows = CS.stratified_sample(1)
    strata = Counter((r["chunk_type"], r["document_id"] if r["chunk_type"] == "record" else None) for r in rows)
    # 텍스트 유형별 1건 + 레코드는 문서별 1건
    assert strata[("record", "DOC-8E5CFCD60A")] == 1 and strata[("record", "DOC-D1DABDE9E3")] == 1
    assert sum(1 for r in rows if r["chunk_type"] == "record") == 3
    assert len(CS.stratified_sample(1, include_records=False)) == 3
