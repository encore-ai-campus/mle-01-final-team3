"""별표 1 판정 행 검색 누락 진단 (합성 광고 후보 같은 라벨 JSONL 입력).

운영 경로(ReviewJob → retrieval_request → search_evidence → search_from_retrieval)로 표본마다
법령 근거를 받아 두 가지를 잰다.

- code_supported: 부적합 표본에서 정답 위반 코드가 반환된 법령 근거의 allowedCodes 중 하나에 있는가.
  운영 모델은 이 조건이 거짓이면 그 코드로 부적합을 낼 수 없다. 이 진단의 1차 지표다.
- gold_hit: 라벨의 정답 법령 근거(evidenceIds 중 law:) 자체가 반환되었는가.

정답 법령 행이 어느 단계에서 빠지는지도 함께 기록한다(_search_target 단계를 그대로 다시 계산).
  orig      원 질의 fused 후보(RERANK_DEPTH) 안 순위. None이면 1차 후보에 없다.
  bm25/dense 원 질의 후보 안 구성 순위
  exp       질의 확장 규칙별 후보 안 순위
  rrf       원 질의+확장 RRF 병합 후 순위
  final     citation 정렬 + prioritize 후 순위(5 이하면 반환)
  subset    판정 조항(시행령 별표 1 행 + 법 제8조제1항 각 호)만 놓고 BM25·Dense를 RRF한 순위(참고)

판정이나 라벨을 검색기에 넣지 않는다. 검색기 코드를 바꾼 뒤 같은 입력으로 다시 돌려 비교한다.

Run:
  $env:PYTHONIOENCODING='utf-8'
  .venv/Scripts/python.exe -m scripts.diagnose_annex1_recall --index-version <색인> --out tmp/annex1_recall/after_step1.json

기본 입력은 검수본 data/data_evaluation/model_train_candidates_v1.jsonl의 APPROVED 표본이다.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import re
import sys

from src.model.build_finetune_data import make_job
from src.retrieval.fusion import rrf_fuse
from src.retrieval.legal_query_expansion import STRATEGY_VERSION, legal_queries
from src.retrieval.product_applicability import RERANK_DEPTH, prioritize
from src.retrieval.search_evidence import _legal_citation, initialize_search
from src.supervisor.retrieval_evidence import TOP_K, retrieval_request, search_from_retrieval
from src.supervisor.violation_codes import load_annex1_codes

JUDGMENT_SUBSET = re.compile(r"^(426e03491e10c123:B001:R\d+|7d237411cc7cb62e:A008:P001:I\d+)$")
LAW_K = TOP_K["LEGAL_PROVISION"]


def _pos(ids: list[str], cid: str) -> int | None:
    return ids.index(cid) + 1 if cid in ids else None


def observed_stages(laws, golds: list[str]) -> dict:
    """실제 반환 결과의 순위만 기록하고 검색을 반복하지 않는다."""
    ids = [law.chunk_id for law in laws]
    return {"gold": {gold: {"final": _pos(ids, gold)} for gold in golds},
            "final_top": [{"chunk_id": cid} for cid in ids]}


def stages(bundle, row: dict, golds: list[str], subset_depth: int) -> dict:
    """search_evidence._search_target과 같은 단계를 다시 계산해 정답 행 위치를 잰다."""
    r = bundle.retriever
    kw = dict(scope="law", as_of_date=row["asOfDate"], date_policy="IN_FORCE", filters={})
    text, category = row["text"], row["productCategory"]
    orig = r.search(text, k=RERANK_DEPTH, **kw)
    expansions = legal_queries(text, category)
    rankings = {"original": orig, **{q.rule: r.search(q.text, k=RERANK_DEPTH, **kw) for q in expansions}}
    fused = rrf_fuse(rankings, k=RERANK_DEPTH * len(rankings)) if expansions else orig
    final = prioritize(sorted(fused, key=lambda h: _legal_citation(h.source_span) is None), category)
    orig_ids, fused_ids, final_ids = ([h.chunk_id for h in hs] for hs in (orig, fused, final))
    subset = {}
    if subset_depth:
        scores: dict[str, float] = {}
        for retriever in (r.bm25, r.dense):
            ids = [h.chunk_id for h in retriever.search(text, k=subset_depth, **kw) if JUDGMENT_SUBSET.match(h.chunk_id)]
            for rank, cid in enumerate(ids, 1):
                scores[cid] = scores.get(cid, 0.0) + 1 / (60 + rank)
        subset_ids = sorted(scores, key=lambda cid: (-scores[cid], cid))
        subset = {g: _pos(subset_ids, g) for g in golds}
    per_gold = {}
    for g in golds:
        hit = next((h for h in orig if h.chunk_id == g), None)
        comp = (hit.components or {}) if hit else {}
        per_gold[g] = {"orig": _pos(orig_ids, g), "bm25": comp.get("bm25", {}).get("rank"),
                       "dense": comp.get("dense", {}).get("rank"),
                       "exp": {name: _pos([h.chunk_id for h in hits], g) for name, hits in rankings.items() if name != "original"},
                       "rrf": _pos(fused_ids, g), "final": _pos(final_ids, g), "subset": subset.get(g)}
    return {"rules": [q.rule for q in expansions], "gold": per_gold,
            "final_top": [{"chunk_id": cid, "orig": _pos(orig_ids, cid)} for cid in final_ids[:LAW_K]]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", type=Path, default=Path("data/data_evaluation/model_train_candidates_v1.jsonl"),
                    help="라벨 JSONL (text, productCategory, asOfDate, decision, violationCode, evidenceIds, reviewStatus)")
    ap.add_argument("--index-version", required=True)
    ap.add_argument("--out", type=Path, default=Path("tmp/annex1_recall/run.json"))
    ap.add_argument("--subset-depth", type=int, default=14000,
                    help="판정 조항 부분집합 순위를 잴 때 각 검색기에서 가져올 후보 수(법령 범위 전체≈13,986). 0이면 생략")
    ap.add_argument("--include-unapproved", action="store_true",
                    help="APPROVED가 아닌 표본(HOLD·DRAFT)도 넣는다. 기본은 승인 표본만")
    ap.add_argument("--observed-only", action="store_true",
                    help="운영 검색을 표본당 한 번만 호출하고 실제 반환 순위만 기록")
    args = ap.parse_args(argv)

    rows = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not args.include_unapproved:
        rows = [row for row in rows if row.get("reviewStatus") == "APPROVED"]
    service = initialize_search(args.index_version, retriever="fused", graph_expansion=False)
    bundle = service._bundle(args.index_version)
    annex1 = load_annex1_codes()
    records, occupancy = [], Counter()
    by_code = defaultdict(lambda: [0, 0])
    for row in rows:
        job = make_job(row)
        response = service.search_evidence(retrieval_request(job, date.fromisoformat(row["asOfDate"])))
        payload = response.model_dump(mode="json")
        if payload["status"] == "FAILED":
            raise SystemExit(f"{row['id']}: 검색 실패 {payload.get('failure')}")
        fixed = search_from_retrieval(payload, job, annex1)
        laws = [e for e in fixed.results if e.evidence_type == "LEGAL_PROVISION"]
        returned = {e.chunk_id for e in fixed.results}
        codes = sorted({c for e in laws for c in e.allowed_codes})
        golds = [v.split(":", 1)[1] for v in row.get("evidenceIds") or [] if v.startswith("law:")]
        code = row.get("violationCode") if row.get("decision") == "UNSUITABLE" else None
        rec = {"id": row["id"], "decision": row.get("decision"), "code": code, "text": row["text"],
               "code_supported": (code in codes) if code else None,
               "gold_hit": all(g in returned for g in golds) if golds else None,
               "returned_law": [{"chunk_id": e.chunk_id, "allowedCodes": e.allowed_codes} for e in laws],
               **(observed_stages(laws, golds) if args.observed_only
                  else stages(bundle, row, golds, args.subset_depth))}
        records.append(rec)
        if args.observed_only:
            print(f"{len(records)}/{len(rows)} {row['id']} code_supported={rec['code_supported']}", flush=True)
        for e in laws:
            occupancy[e.chunk_id.split(":", 1)[0]] += 1
        if code:
            by_code[code][0] += rec["code_supported"]
            by_code[code][1] += 1

    unsuitable = [r for r in records if r["code"]]
    exceptions = [r for r in records if r["decision"] == "SUITABLE" and r["gold"]]
    gold_rows = [g for r in records for g in r["gold"].values()]
    summary = {
        "index_version": args.index_version, "search_strategy": STRATEGY_VERSION, "input": str(args.input), "rows": len(rows),
        "code_supported": f"{sum(r['code_supported'] for r in unsuitable)}/{len(unsuitable)}",
        "suitable_exception_gold_hit": f"{sum(bool(r['gold_hit']) for r in exceptions)}/{len(exceptions)}",
        "gold_law_rows_in_final_top5": f"{sum(bool(g['final'] and g['final'] <= LAW_K) for g in gold_rows)}/{len(gold_rows)}",
        "gold_law_rows_missing_from_first_stage": (None if args.observed_only
                                                   else sum(g["orig"] is None for g in gold_rows)),
        "gold_law_rows_subset_top5": (f"{sum(bool(g['subset'] and g['subset'] <= LAW_K) for g in gold_rows)}/{len(gold_rows)}"
                                      if args.subset_depth and not args.observed_only else None),
        "by_code": {code: f"{ok}/{n}" for code, (ok, n) in sorted(by_code.items())},
        "law_slot_occupancy_by_document": occupancy.most_common(10),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "records": records}, ensure_ascii=False, indent=1), encoding="utf-8")
    json.dump(summary, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
