import json
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from src.data_extraction import pipeline as P


def _rec(chunk_id, notes=None):
    rec = {"source": {"chunk_id": chunk_id}, "entities": [], "relationships": []}
    if notes:
        rec["notes"] = notes
    return rec


def test_is_failed_detects_llm_and_ocr_failures():
    assert P.is_failed(_rec("a", ["LLM NER/RE 실패: APIError"]))
    assert P.is_failed(_rec("a", ["OCR 검증 실패, 규칙 결과 유지: Timeout"]))
    assert not P.is_failed(_rec("a", ["mock: LLM 미호출(배선 검증용 빈 결과)."]))
    assert not P.is_failed(_rec("a"))


def test_load_done_drops_failed_and_truncated_lines(tmp_path):
    out = tmp_path / "out.jsonl"
    out.write_text(
        json.dumps(_rec("ok1")) + "\n"
        + json.dumps(_rec("bad", ["LLM NER/RE 실패: X"])) + "\n"
        + json.dumps(_rec("ok2")) + "\n"
        + '{"source": {"chunk_id": "cut"',   # 중단으로 잘린 줄
        encoding="utf-8",
    )
    done, kept = P.load_done(out)
    assert done == {"ok1", "ok2"}
    assert len(kept) == 2 and all(line.endswith("\n") for line in kept)


def test_bounded_map_keeps_input_order():
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(P.bounded_map(pool, lambda x: x * 2, iter(range(50)), window=3)) == [x * 2 for x in range(50)]


def test_usage_client_accumulates_tokens():
    resp = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3))
    inner = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: resp)))
    client = P.UsageClient(inner)
    client.chat.completions.create(model="m")
    client.chat.completions.create(model="m")
    assert client.usage == {"calls": 2, "prompt_tokens": 20, "completion_tokens": 6}


def _chunks(tmp_path):
    rows = [
        {"document_id": "D1", "chunk_id": "D1:1", "chunk_type": "guide", "text": "건강기능식품 광고 해설 문단입니다."},
        {"document_id": "D1", "chunk_id": "D1:2", "chunk_type": "guide", "text": "짧"},
        {"document_id": "D2", "chunk_id": "D2:1", "chunk_type": "guide", "text": "다른 문서의 해설 문단입니다."},
    ]
    src = tmp_path / "chunks.jsonl"
    src.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return src


def _run(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["pipeline", *argv])
    P.main()


def test_routes_filter_documents_and_resume(tmp_path, monkeypatch, capsys):
    src, out = _chunks(tmp_path), tmp_path / "out.jsonl"
    base = ["--jsonl", str(src), "--out", str(out), "--mock-llm", "--routes", "llm_nerre", "--document-id", "D1,D2"]

    _run(monkeypatch, base + ["--workers", "2"])
    ids = [json.loads(line)["source"]["chunk_id"] for line in out.read_text(encoding="utf-8").splitlines()]
    assert ids == ["D1:1", "D2:1"]                     # skip 경로(D1:2)는 필터로 빠짐
    summary = json.loads(capsys.readouterr().out.split("\n}")[0] + "\n}")
    assert summary["route_filtered"] == 1

    _run(monkeypatch, base + ["--resume"])
    ids = [json.loads(line)["source"]["chunk_id"] for line in out.read_text(encoding="utf-8").splitlines()]
    assert ids == ["D1:1", "D2:1"]                     # 다시 실행해도 중복 없음
    summary = json.loads(capsys.readouterr().out.split("\n}")[0] + "\n}")
    assert summary["resumed_skip"] == 2


def test_rejects_filter_selects_only_rejected_chunks(tmp_path, monkeypatch):
    src, out = _chunks(tmp_path), tmp_path / "retry.jsonl"
    rejects = tmp_path / "rejects.jsonl"
    rejects.write_text(json.dumps({"record_id": "ex-1", "chunk_id": "D2:1",
                                   "document_id": "D2", "reason": "missing_key"}) + "\n",
                       encoding="utf-8")
    _run(monkeypatch, ["--jsonl", str(src), "--out", str(out), "--mock-llm",
                     "--routes", "llm_nerre", "--rejects", str(rejects)])
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert [row["source"]["chunk_id"] for row in rows] == ["D2:1"]
