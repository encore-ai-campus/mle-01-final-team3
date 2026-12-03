import json

import pytest

from conftest import FakeEmbedder


def test_smoke_selection_is_deterministic_and_includes_evaluation_answers(retrieval_corpus, tmp_path):
    from scripts.build_dense_index import select_smoke_eval
    path = tmp_path / "eval.jsonl"
    path.write_text(json.dumps({"answer": {"relevant_chunk_ids": ["book:1"], "allowed_answer_chunk_ids": ["z:1", "missing"]}}), encoding="utf-8")
    chunks = retrieval_corpus["chunks"]
    assert select_smoke_eval(chunks, path, sample_size=1) == select_smoke_eval(chunks, path, sample_size=1)
    selected = select_smoke_eval(chunks, path, sample_size=1)
    assert {"book:1", "z:1"} <= set(selected)
    assert len(selected) == 3


def test_evaluation_cli_records_each_retriever_and_date_policy(retrieval_corpus, tmp_path, monkeypatch):
    from scripts import run_retrieval_poc as cli
    from src.retrieval.dense_index import DenseRetriever, build_dense_index

    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k:v for k,v in f.items() if k != "chunks"})
    dense = DenseRetriever.load(out, embedder=FakeEmbedder(), chunk_path=f["chunk_path"])
    monkeypatch.setattr(DenseRetriever, "load", classmethod(lambda cls, *a, **kw: dense))
    cases = tmp_path / "eval.jsonl"
    cases.write_text(json.dumps({"record_type": "search_evaluation_case", "case_id": "Q01", "query": "광고",
                                 "answer": {"relevant_chunk_ids": ["z:1"], "citation": "광고"}}), encoding="utf-8")
    record_dir = tmp_path / "runs"
    assert cli.main(["--case", "all", "--eval-path", str(cases), "--out-dir", str(record_dir),
                     "--retriever", "bm25,dense,fused", "--dense-index", str(out),
                     "--scope", "all,law", "--as-of-date", "2026-12-01", "--date-policy", "IN_FORCE"]) == 0
    path = next(record_dir.glob("*.json"))
    record = json.loads(path.read_text(encoding="utf-8"))
    assert len(record["variants"]) == 6
    assert record["index"]["dense"]["index_version"] == out.name
    assert record["variants"][0]["as_of_date"] == "2026-12-01"
    for variant in record["variants"]:
        assert variant["date_policy"] == "IN_FORCE"
        assert len(variant["cases"][0]["results"]) <= 2
        if variant["retriever"] != "bm25":
            assert variant["cases"][0]["query_tokens"] is None


def test_date_policy_rejects_legacy_current_option():
    from scripts.run_retrieval_poc import main
    with pytest.raises(SystemExit):
        main(["--as-of-date", "2026-12-01", "--date-policy", "IN_FORCE", "--current", "off"])


def test_full_build_rejects_benchmark_for_different_corpus(retrieval_corpus, monkeypatch):
    from scripts import build_dense_index as cli
    monkeypatch.setattr(cli, "SentenceTransformerEmbedder", lambda **kw: FakeEmbedder())
    f = retrieval_corpus
    f["out_root"].mkdir()
    (f["out_root"] / "smoke_benchmark.json").write_text(json.dumps({
        "estimated_full_seconds": 1, "corpus_sha256": "different", "model": {},
        "batch_size": 32, "num_threads": 8}), encoding="utf-8")
    with pytest.raises(SystemExit):
        cli.main(["--full", "--chunk-path", str(f["chunk_path"]), "--out-root", str(f["out_root"])])


def test_smoke_benchmark_uses_cumulative_encoding_time(retrieval_corpus, monkeypatch):
    from scripts import build_dense_index as cli
    from src.retrieval.dense_index import build_dense_index
    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k:v for k,v in f.items() if k != "chunks"})
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["build"].update(seconds=1, encoding_seconds=1200, encoded_chunk_count=4)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(cli, "SentenceTransformerEmbedder", lambda **kw: FakeEmbedder())
    monkeypatch.setattr(cli, "build_dense_index", lambda **kw: out)
    cli.main(["--smoke", "4", "--chunk-path", str(f["chunk_path"]), "--out-root", str(f["out_root"])])
    benchmark = json.loads((f["out_root"] / "smoke_benchmark.json").read_text())
    assert benchmark["estimated_full_seconds"] == 1200
    assert benchmark["measurement"] == "cumulative_shards"


def test_gpu_full_command_passes_cuda_device(retrieval_corpus, monkeypatch):
    from scripts import build_dense_index as cli
    from src.retrieval.dense_index import build_dense_index
    f = retrieval_corpus
    out = build_dense_index(embedder=FakeEmbedder(), **{k: v for k, v in f.items() if k != "chunks"})
    devices = []
    monkeypatch.setattr(cli, "SentenceTransformerEmbedder", lambda **kw: (devices.append(kw["device"]) or FakeEmbedder()))
    monkeypatch.setattr(cli, "build_dense_index", lambda **kw: out)
    assert cli.main(["--full", "--allow-long-run", "--device", "cuda", "--chunk-path", str(f["chunk_path"]),
                     "--out-root", str(f["out_root"])]) == 0
    assert devices == ["cuda"]
