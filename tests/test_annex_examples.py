import threading
from types import SimpleNamespace

import numpy as np
import pytest

from src.retrieval.annex_examples import extract
from src.retrieval.bm25_retriever import SearchHit
from src.retrieval.search_evidence import EvidenceSearchService, SearchFailure, example_ranking
from scripts.calibrate_example_threshold import calibrate


def test_extract_drops_explanations_and_descriptions():
    chunks = [{"document_id": "f32c7bd98edadb61", "chunk_id": "guide:1", "text":
               "03 건강기능식품\n• 부당한 광고 문구\n- 다이어트 음료에요!\n→ 해설입니다\n"
               "- 제품 이용 전후 비교 사진 등 체험기 이용한 광고\n- 키성장에 도움을 줍니다.\n• 행정처분"}]
    by_item, dropped, warnings = extract(chunks)
    assert [p["phrase"] for p in by_item[3]] == ["다이어트 음료에요!", "키성장에 도움을 줍니다."]
    assert [(p["phrase"], p["reason"], p["source_chunk_id"]) for p in dropped] == [
        ("→ 해설입니다", "explanation", "guide:1"),
        ("제품 이용 전후 비교 사진 등 체험기 이용한 광고", "description", "guide:1")]
    assert warnings == []


def test_extract_filters_after_joining_continuation_lines():
    chunks = [{"document_id": "f32c7bd98edadb61", "chunk_id": "guide:2", "text":
               "05 소비자를 기만\n• 부당한 광고 문구\n- “15키로빠졌어여...”,\n"
               "“3키로 감량했구요~...” 등 체험기 이용한 광고\n- 피로회복 도우미\n• 행정처분"}]
    by_item, dropped, _ = extract(chunks)
    assert [p["phrase"] for p in by_item[5]] == ["피로회복 도우미"]
    assert [(p["phrase"], p["reason"]) for p in dropped] == [
        ("“15키로빠졌어여...”, “3키로 감량했구요~...” 등 체험기 이용한 광고", "description")]


def test_build_writes_candidates_only_and_activate_turns_them_on(tmp_path, monkeypatch):
    import json
    from src.retrieval import annex_examples as AE
    guide = {"document_id": "f32c7bd98edadb61", "chunk_id": "f32c7bd98edadb61:PG035:S0061",
             "text": "03 건강기능식품\n• 부당한 광고 문구\n- 다이어트 음료에요!\n• 행정처분"}
    head = {"document_id": "426e03491e10c123", "chunk_id": "426e03491e10c123:B001:R012",
            "annex_item": "3", "annex_subitem": None, "text": "3. 건강기능식품이 아닌 것을"}
    chunk_path, out, codes = tmp_path / "chunks.jsonl", tmp_path / "examples.json", tmp_path / "codes.json"
    chunk_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in (guide, head)) + "\n", encoding="utf-8")
    codes.write_text(json.dumps({"rows": [{"chunkId": head["chunk_id"], "codes": ["3"]}]}), encoding="utf-8")
    monkeypatch.setattr(AE, "CODES_PATH", codes)
    AE.build(chunk_path, out)
    assert AE.load_example_meta(out) == []                     # 다시 만들어도 운영 검색은 꺼진 채
    data = json.loads(out.read_text(encoding="utf-8"))
    assert list(data["candidateTargets"]) == [head["chunk_id"]]
    assert data["activation"] == AE.ACTIVATION_PENDING
    AE.activate(out)
    assert [m["phrase"] for m in AE.load_example_meta(out)] == ["다이어트 음료에요!"]


def _hit(cid, text):
    return SearchHit(1, 0.2, cid, "item", "법령", "별표 1", "data/data_parsing/law/x.json", None, text)


def test_example_ranking_respects_threshold_and_keeps_original_hit():
    hit = _hit("annex:3", "별표 행 원문")
    bundle = SimpleNamespace(example_vectors=np.array([[1., 0.]], dtype=np.float32),
                             example_meta=[{"phrase": "다이어트 음료", "chunk_id": "annex:3",
                                            "source_chunk_id": "guide:1"}],
                             dense=SimpleNamespace(embedder=SimpleNamespace(encode_query=lambda _: np.array([0.8, 0.6]))))
    assert example_ranking(bundle, "광고", [hit], 0.81) == ([], [])
    ranked, trace = example_ranking(bundle, "광고", [hit], 0.79)
    assert ranked == [hit]
    assert ranked[0].text == "별표 행 원문"
    assert trace[0]["phrase"] == "다이어트 음료"
    assert trace[0]["score"] == pytest.approx(0.8)


def test_invalid_example_target_fails_at_service_start(monkeypatch, tmp_path):
    from src.retrieval import search_evidence as module

    index_root = tmp_path / "indexes"
    directory = index_root / "v1"
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(
        '{"model": {"name": "fake"}, "index_text_format": "ctx-v2-annex-heading"}', encoding="utf-8")
    (directory / "document_registry.csv").write_text("document_id,title\n", encoding="utf-8")
    dense = SimpleNamespace(chunks=[], embedder=SimpleNamespace(encode_documents=lambda _: []))
    monkeypatch.setattr(module.DenseRetriever, "load", lambda *a, **kw: dense)
    monkeypatch.setattr(module, "load_example_meta", lambda: [
        {"chunk_id": "missing", "phrase": "광고", "source_chunk_id": "guide:1"}])
    service = EvidenceSearchService(index_root=index_root, retriever="dense")
    with pytest.raises(SearchFailure, match="판정 행 집합에 없음"):
        service.initialize("v1")


def test_service_encodes_each_active_phrase_when_loading_index(monkeypatch, tmp_path):
    from src.retrieval import search_evidence as module

    index_root = tmp_path / "indexes"
    directory = index_root / "v1"
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(
        '{"model": {"name": "fake"}, "index_text_format": "ctx-v2-annex-heading"}', encoding="utf-8")
    (directory / "document_registry.csv").write_text("document_id,title\n", encoding="utf-8")
    cid = "426e03491e10c123:B001:R012"
    encoded = []
    embedder = SimpleNamespace(encode_documents=lambda texts: encoded.append(texts) or
                               np.array([[1., 0.]], dtype=np.float32))
    dense = SimpleNamespace(chunks=[{"chunk_id": cid}], embedder=embedder, meta={"index_version": "v1"})
    monkeypatch.setattr(module.DenseRetriever, "load", lambda *a, **kw: dense)
    monkeypatch.setattr(module, "load_example_meta", lambda: [
        {"chunk_id": cid, "phrase": "다이어트 음료", "source_chunk_id": "guide:1"}])
    bundle = EvidenceSearchService(index_root=index_root, retriever="dense")._bundle("v1")
    assert encoded == [["다이어트 음료"]]
    assert bundle.example_vectors.shape == (1, 2)
    assert bundle.example_meta[0]["chunk_id"] == cid


def test_calibration_uses_only_guide_phrases_and_other_item_p95():
    phrases = {1: [{"phrase": "a"}, {"phrase": "b"}],
               2: [{"phrase": "c"}, {"phrase": "d"}],
               9: [{"phrase": "ignored"}]}
    vectors = np.array([[1., 0.], [0.9, 0.4358899], [0., 1.], [0.4358899, 0.9]], dtype=np.float32)
    embedder = SimpleNamespace(encode_documents=lambda texts: vectors if len(texts) == 4 else None)
    result = calibrate(phrases, embedder)
    assert result["phrase_count"] == 4
    assert result["same_item_median"] > result["other_item_p95"]
    assert result["usable"] is True


def test_matching_example_reserves_original_annex_row(monkeypatch):
    from src.retrieval import search_evidence as module

    monkeypatch.setattr(module, "legal_queries", lambda *_: [])
    monkeypatch.setattr(module, "usable_codes_for_hit", lambda hit, _: ["3"] if hit.chunk_id == "annex:3" else [])
    ordinary, annex = _hit("ordinary", "일반 근거"), _hit("annex:3", "별표 행 원문")

    class Retriever:
        def search(self, query, **options):
            return [annex] if "allowed_chunk_ids" in options else [ordinary]

    bundle = SimpleNamespace(retriever=Retriever(), encoder_lock=threading.RLock(),
                             judgment_ids=frozenset({"annex:3"}),
                             dense=SimpleNamespace(embedder=SimpleNamespace(
                                 encode_query=lambda _: np.array([1., 0.]))),
                             example_vectors=np.array([[1., 0.]], dtype=np.float32),
                             example_meta=[{"chunk_id": "annex:3", "phrase": "다이어트 음료",
                                            "source_chunk_id": "guide:1"}])
    parsed = SimpleNamespace(topK={"LEGAL_PROVISION": 1}, asOfDate="2026-12-03",
                             datePolicy="IN_FORCE", filters={}, requestId="test",
                             claim=SimpleNamespace(text="다이어트 음료"),
                             product=SimpleNamespace(productCategory="GENERAL_FOOD"))
    result = EvidenceSearchService()._search_target(bundle, parsed, "LEGAL_PROVISION", "다이어트 음료")
    assert [h.chunk_id for h in result] == ["annex:3"]
    assert result[0].text == "별표 행 원문"
