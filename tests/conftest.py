"""Small deterministic retrieval fixtures; no external model or network."""
import csv
import hashlib
import json
import os

import numpy as np
import pytest

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"  # 테스트 실행이 실제 Langfuse 프로젝트에 기록되지 않게 한다


class FakeEmbedder:
    name, revision, dim, max_seq_length = "fake/emb", "0" * 40, 8, 64

    def encode_documents(self, texts, batch_size=32):
        vectors = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            for pair in [text[j:j+2] for j in range(max(1, len(text)-1))]:
                vectors[i, int.from_bytes(hashlib.sha256(pair.encode()).digest()[:2], "big") % self.dim] += 1
            if not vectors[i].any():
                vectors[i, 0] = 1
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def encode_query(self, text):
        return self.encode_documents([text])[0]

    def count_tokens(self, text):
        return len(text)


@pytest.fixture
def retrieval_corpus(tmp_path):
    rows = []
    docs = [("z", "광고 표시 법령", "2020-01-01", "", True),
            ("old", "과거 광고", "2020-01-01", "2026-12-01", True),
            ("next", "시행 예정 광고", "2028-01-01", "", False),
            ("book", "광고 사례 😀", "", "", False)]
    for doc, text, *_ in docs:
        rows.append({"document_id": doc, "chunk_id": doc + ":1", "chunk_type": "item" if doc != "book" else "guide",
                     "text": text, "source_path": "data/data_parsing/" + ("law/" if doc != "book" else "reference/") + doc + ".json",
                     "source_span": "제8조" if doc != "book" else "page 1", "source_page": 1})
    path = tmp_path / "text_chunks.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    registry = tmp_path / "registry.csv"
    status = tmp_path / "status.csv"
    with registry.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["document_id", "title", "version", "source_path"])
        writer.writeheader()
        writer.writerows({"document_id": d, "title": t, "version": "v1", "source_path": r["source_path"]}
                         for (d, t, *_), r in zip(docs, rows))
    with status.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["document_id", "status", "effective_from", "effective_to", "validity_verified"])
        writer.writeheader()
        writer.writerows({"document_id": d, "status": st, "effective_from": start, "effective_to": end,
                          "validity_verified": verified}
                         for (d, _, start, end, verified), st in zip(docs, ("current", "past", "scheduled", "not_applicable")))
    return {"chunks": rows, "chunk_path": path, "registry_path": registry, "status_path": status,
            "out_root": tmp_path / "indexes"}


@pytest.fixture(autouse=True)
def _default_vector_backend(monkeypatch):
    """.env의 DENSE_VECTOR_BACKEND가 검사에 섞이지 않게 한다(deepeval 플러그인이 .env를 읽는다).
    pgvector 검사는 테스트 안에서 직접 켠다."""
    monkeypatch.delenv("DENSE_VECTOR_BACKEND", raising=False)


@pytest.fixture(autouse=True)
def _no_guardrail_trace(monkeypatch):
    """테스트는 실제 Langfuse로 가드레일 이력을 보내지 않는다 (워커 테스트가 .env를 읽어도)."""
    from src.guardrail import trace
    monkeypatch.setenv("AGENT_GUARDRAIL_TRACE", "off")
    trace._reset_for_tests()
    yield
    trace._reset_for_tests()
