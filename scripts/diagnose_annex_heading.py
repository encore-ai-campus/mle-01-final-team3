"""별표 목 행 호 제목(ctx-v2-annex-heading)이 BM25 순위에 준 영향을 표본별로 나눠 본다.

2×2 실험에서 색인 문맥 v2는 L01·L02·HONEY의 정답 순위를 떨어뜨렸다. 이 스크립트는 같은 청크 파일로
BM25 색인을 v1(호 제목 없음)과 v2(현재 코드) 두 벌 만들고, 원문 질의와 법령 확장 질의마다 다음을 비교한다.
- 정답 코드를 지지하는 첫 법령 청크의 순위, 정답 별표 행의 순위 (DEPTH까지)
- v2에서 정답 위로 새로 올라온 청크와, 그중 정답과 같은 호에 속한 별표 형제 행의 수

Dense·Fused 점수는 GPU 색인이 필요해 여기서 보지 않는다. BM25 결과만으로 Fused 회귀를 단정하지 않는다.
Run: uv run python -m scripts.diagnose_annex_heading
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from scripts.eval_provenance import group_duplicates, run_provenance
from scripts.verify_violation_labels import LABEL_PATH, LEGACY_IDS, code_rows
import src.retrieval.bm25_retriever as bm25
from src.retrieval.legal_query_expansion import legal_queries
from src.supervisor.violation_codes import ANNEX1_CODE_MAP, allowed_codes, load_annex1_codes

ROOT = bm25.ROOT
OUT_PATH = ROOT / "data/data_evaluation/retrieval_poc_runs/annex_heading_bm25_diagnosis.json"
DEPTH = 300
AS_OF, POLICY = "2026-12-02", "IN_FORCE"
HONEY = {"sample_id": "HONEY", "advertisement_copy": "면역력 강화, 피로회복", "violation_type_code": "3"}


def build(with_heading: bool) -> bm25.BM25Retriever:
    if with_heading:
        return bm25.BM25Retriever.from_store()
    original = bm25.annex_row_headings
    bm25.annex_row_headings = lambda chunks: {}
    try:
        return bm25.BM25Retriever.from_store(use_cache=False)
    finally:
        bm25.annex_row_headings = original


def family_key(chunk_id: str | None, chunks: dict[str, dict], headings: dict[str, str]) -> str | None:
    """같은 호에 속한 별표 행을 묶는 키: 목 행은 붙은 호 제목, 호 행(예: 3호 R012)은 자기 본문."""
    if chunk_id is None:
        return None
    if chunk_id in headings:
        return headings[chunk_id]
    chunk = chunks.get(chunk_id) or {}
    if chunk.get("table_role") == "row" and bm25._ANNEX_ITEM.match(chunk.get("text") or ""):
        return (chunk.get("text") or "").strip()
    return None


def ranks(hits, code: str, row: str | None, codes: dict[str, list[str]]) -> dict:
    def supports(hit):
        span = hit.source_span if hit.source_span and ("제" in hit.source_span or "별표" in hit.source_span) else None
        return code in allowed_codes(hit.document_title, span, hit.chunk_id, codes)
    return {"code_rank": next((i for i, h in enumerate(hits, 1) if supports(h)), None),
            "row_rank": next((i for i, h in enumerate(hits, 1) if h.chunk_id == row), None)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args(argv)
    codes = load_annex1_codes()
    rows_by_code = code_rows(codes)
    with LABEL_PATH.open(encoding="utf-8") as source:
        labels = sorted((r for r in map(json.loads, source) if r.get("sample_id") in LEGACY_IDS),
                        key=lambda r: r["sample_id"])
    unique = set(group_duplicates(labels, "sample_id", "advertisement_copy"))
    samples = [r for r in labels if r["sample_id"] in unique] + [HONEY]
    print("BM25 v2(호 제목 포함) 색인 준비…", flush=True)
    v2 = build(True)
    print("BM25 v1(호 제목 없음) 색인 준비…", flush=True)
    v1 = build(False)
    headings = bm25.annex_row_headings(v2.chunks)
    by_id = {c["chunk_id"]: c for c in v2.chunks}
    results = []
    for sample in samples:
        code = sample["violation_type_code"]
        row = rows_by_code.get(code)
        queries = [("original", sample["advertisement_copy"])] + [
            (q.rule, q.text) for q in legal_queries(sample["advertisement_copy"], "GENERAL_FOOD")]
        entry = {"sample_id": sample["sample_id"], "code": code, "row": row,
                 "row_heading_added": headings.get(row), "queries": []}
        gold_family = family_key(row, by_id, headings)
        for rule, text in queries:
            hits = {name: r.search(text, k=DEPTH, scope="law", as_of_date=AS_OF, date_policy=POLICY)
                    for name, r in (("v1", v1), ("v2", v2))}
            r1, r2 = (ranks(hits[n], code, row, codes) for n in ("v1", "v2"))
            cut = r2["row_rank"] or r2["code_rank"] or DEPTH + 1
            above_v1 = {h.chunk_id for h in hits["v1"][:cut - 1]}
            risers = [h.chunk_id for h in hits["v2"][:cut - 1] if h.chunk_id not in above_v1]
            siblings = [cid for cid in risers if gold_family and family_key(cid, by_id, headings) == gold_family]
            entry["queries"].append({"rule": rule, "v1": r1, "v2": r2, "new_above_target_in_v2": risers,
                                     "same_item_annex_siblings": siblings,
                                     "annex_rows_among_new": sum(cid in headings for cid in risers)})
            print(f"{sample['sample_id']:5} {code:4} {rule:26} code {r1['code_rank']}→{r2['code_rank']}  "
                  f"row {r1['row_rank']}→{r2['row_rank']}  새로 위: {len(risers)} (별표 행 "
                  f"{entry['queries'][-1]['annex_rows_among_new']}, 같은 호 형제 {len(siblings)})", flush=True)
        results.append(entry)
    report = {"run_at": datetime.now(timezone.utc).isoformat(), "retriever": "bm25", "depth": DEPTH,
              "as_of_date": AS_OF, "date_policy": POLICY,
              "provenance": run_provenance(index_version=None, files={"labels": LABEL_PATH, "annex1_code_map": ANNEX1_CODE_MAP}),
              "index_text": {"v1": "annex row headings disabled in this run (cache bypassed)", "v2": bm25.TOKENIZER_VERSION},
              "note": "BM25 단독 진단. Dense·Fused 순위와 최종 상위 5건 순위는 이 결과로 대신할 수 없다.",
              "samples": results}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
