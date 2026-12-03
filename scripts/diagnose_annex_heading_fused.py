"""별표 목 행 호 제목(ctx-v2-annex-heading)이 최종 법령 상위 5건을 바꾼 경로를 BM25·Dense로 나눠 본다.

색인 v1(호 제목 없음)과 v2 Dense 색인 폴더를 직접 불러오고, BM25도 같은 형식으로 두 벌 만든 뒤
검색 어댑터와 같은 순서(원문·확장 질의마다 BM25+Dense RRF → 질의 간 RRF → 조항 위치·적용성 정렬 → 상위 5건)로
최종 결과를 다시 계산한다. 현재 코드는 ctx-v1 Dense를 fused 검색에서 거부하므로 서비스 초기화를 거치지 않는다.

표본마다 남기는 것
- v1·v2 최종 상위 5건과 정답 코드 순위 (2×2 원자료와 대조용)
- 정답 위로 새로 올라온 청크마다: 질의별 BM25·Dense 순위, 별표 행이면 코드와 붙은 호 제목, 정답과 같은 호인지
- 정답 별표 행의 질의별 BM25·Dense 순위

Run: uv run python -m scripts.diagnose_annex_heading_fused --v1 <ctx-v1 색인 폴더> --v2 <ctx-v2 색인 폴더>
"""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
import threading

from scripts.diagnose_annex_heading import HONEY, family_key
from scripts.eval_provenance import group_duplicates, run_provenance
from scripts.verify_violation_labels import LABEL_PATH, LEGACY_IDS, code_rows
import src.retrieval.bm25_retriever as bm25
from src.retrieval.dense_index import DenseRetriever
from src.retrieval.evidence_contract import SearchRequest
from src.retrieval.fusion import FusedRetriever
from src.retrieval.legal_query_expansion import legal_queries
from src.retrieval.search_evidence import EvidenceSearchService, _Bundle, _legal_citation
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.review_jobs import ReviewJob
from src.supervisor.violation_codes import ANNEX1_CODE_MAP, allowed_codes, load_annex1_codes

OUT_PATH = bm25.ROOT / "data/data_evaluation/retrieval_poc_runs/annex_heading_fused_diagnosis.json"
AS_OF = date(2026, 12, 2)
DEPTH = 100  # = FUSION_DEPTH, 질의별 BM25·Dense 후보 깊이


def bundle_for(name: str, dense: DenseRetriever, with_heading: bool) -> _Bundle:
    """검색 어댑터처럼 Dense 색인의 청크·메타데이터 사본으로 BM25를 만든다. v1은 호 제목을 끈다."""
    original = bm25.annex_row_headings
    if not with_heading:
        bm25.annex_row_headings = lambda chunks: {}
    try:
        retriever = FusedRetriever.from_dense(dense)
    finally:
        bm25.annex_row_headings = original
    with (dense.index_dir / "document_registry.csv").open(encoding="utf-8-sig", newline="") as fh:
        registry = {row["document_id"]: row for row in csv.DictReader(fh)}
    return _Bundle(name, dense, retriever, {c["chunk_id"]: c for c in dense.chunks}, registry, threading.RLock())


def component_ranks(bundle: _Bundle, queries, chunk_ids, parsed) -> dict:
    """질의별 BM25·Dense 순위 (DEPTH 밖이면 None)."""
    kw = dict(scope="law", as_of_date=parsed.asOfDate, date_policy=parsed.datePolicy, filters=parsed.filters)
    out = {cid: {} for cid in chunk_ids}
    with bundle.encoder_lock:
        for rule, text in queries:
            lists = {"bm25": bundle.retriever.bm25.search(text, DEPTH, **kw),
                     "dense": bundle.retriever.dense.search(text, DEPTH, **kw)}
            ranks = {name: {h.chunk_id: i for i, h in enumerate(hits, 1)} for name, hits in lists.items()}
            for cid in chunk_ids:
                out[cid][rule] = {name: ranks[name].get(cid) for name in lists}
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v1", type=Path, required=True, help="ctx-v1 Dense 색인 폴더")
    parser.add_argument("--v2", type=Path, required=True, help="ctx-v2-annex-heading Dense 색인 폴더")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args(argv)
    print("Dense 색인 불러오기(임베딩 모델 포함)…", flush=True)
    dense_v1 = DenseRetriever.load(args.v1)
    dense_v2 = DenseRetriever.load(args.v2, embedder=dense_v1.embedder)
    for path, dense, fmt in ((args.v1, dense_v1, "ctx-v1"), (args.v2, dense_v2, "ctx-v2-annex-heading")):
        if dense.meta["index_text_format"] != fmt:
            parser.error(f"{path.name}: index_text_format이 {fmt}가 아니다")
    print("BM25 두 벌 준비…", flush=True)
    bundles = {"v1": bundle_for("v1", dense_v1, False), "v2": bundle_for("v2", dense_v2, True)}
    service = EvidenceSearchService()  # 그래프 없음. _search_target만 쓴다
    codes = load_annex1_codes()
    rows_by_code = code_rows(codes)
    chunks = bundles["v2"].chunks
    headings = bm25.annex_row_headings(dense_v2.chunks)
    with LABEL_PATH.open(encoding="utf-8") as source:
        labels = sorted((r for r in map(json.loads, source) if r.get("sample_id") in LEGACY_IDS),
                        key=lambda r: r["sample_id"])
    unique = set(group_duplicates(labels, "sample_id", "advertisement_copy"))
    samples = [r for r in labels if r["sample_id"] in unique] + [HONEY]
    results = []
    for sample in samples:
        code, gold = sample["violation_type_code"], rows_by_code.get(sample["violation_type_code"])
        job = ReviewJob.model_validate({
            "schemaVersion": "1.0", "runId": "diag-" + sample["sample_id"], "reviewId": "diag", "stage": "AI_SCREENING",
            "title": "광고 원문 검색 검증", "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE",
            "mainIngredients": [], "text": sample["advertisement_copy"], "attachments": []})
        parsed = SearchRequest.model_validate(retrieval_request(job, AS_OF))
        query = parsed.claim.text
        queries = [("original", query)] + [(q.rule, q.text) for q in legal_queries(query, "GENERAL_FOOD")]
        entry = {"sample_id": sample["sample_id"], "code": code, "gold_row": gold}
        for name, bundle in bundles.items():
            hits = service._search_target(bundle, parsed, "LEGAL_PROVISION", query)
            top = []
            for hit in hits:
                citation = _legal_citation(hit.source_span)
                title = bundle.registry.get(hit.chunk_id.split(":")[0], {}).get("title") or hit.document_title
                top.append({"chunk_id": hit.chunk_id, "codes": allowed_codes(title, citation, hit.chunk_id, codes)})
            entry[name] = {"top5": top, "code_rank": next((i for i, t in enumerate(top, 1) if code in t["codes"]), None)}
        cut = entry["v2"]["code_rank"] or 6
        risers = [t["chunk_id"] for t in entry["v2"]["top5"][:cut - 1]
                  if t["chunk_id"] not in {x["chunk_id"] for x in entry["v1"]["top5"][:cut - 1]}]
        watch = list(dict.fromkeys([*risers, *([gold] if gold else [])]))
        comp = {name: component_ranks(bundle, queries, watch, parsed) for name, bundle in bundles.items()}
        gold_family = family_key(gold, chunks, headings) if gold else None
        entry["risers"] = [{
            "chunk_id": cid, "codes": codes.get(cid), "heading_added": headings.get(cid),
            "same_item_as_gold": bool(gold_family) and family_key(cid, chunks, headings) == gold_family,
            "text": (chunks[cid].get("text") or "")[:60], "ranks": {n: comp[n][cid] for n in comp}} for cid in risers]
        entry["gold_ranks"] = {n: comp[n][gold] for n in comp} if gold else None
        results.append(entry)
        print(f"{sample['sample_id']:5} {code:4} 최종 정답 코드 순위 v1 {entry['v1']['code_rank']} → v2 {entry['v2']['code_rank']}"
              f" | 새로 위: {len(risers)}건 (같은 호 {sum(r['same_item_as_gold'] for r in entry['risers'])})", flush=True)
    report = {"run_at": datetime.now(timezone.utc).isoformat(), "depth": DEPTH, "as_of_date": AS_OF.isoformat(),
              "provenance": run_provenance(index_version=None, files={"labels": LABEL_PATH, "annex1_code_map": ANNEX1_CODE_MAP}),
              "indexes": {"v1": dense_v1.meta["index_version"], "v2": dense_v2.meta["index_version"]},
              "expansion": "현재 코드(확장 v2). 2×2에서 색인 효과는 확장 버전과 무관했다",
              "note": "검색 근거 순위 진단이며 Agent 판정 정확도가 아니다. 그래프 확장은 끈 상태.",
              "samples": results}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
