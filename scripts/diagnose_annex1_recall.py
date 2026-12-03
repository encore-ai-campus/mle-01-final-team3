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
  rrf       원 질의 BM25+Dense RRF 순위(법령 전체)
  final     실제 예약 병합 후 순위(5 이하면 반환)
  subset    판정 조항 54행 안에서 원 질의+확장 질의를 RRF한 순위

판정이나 라벨을 검색기에 넣지 않는다. 검색기 코드를 바꾼 뒤 같은 입력으로 다시 돌려 비교한다.

Run:
  $env:PYTHONIOENCODING='utf-8'
  .venv/Scripts/python.exe -m scripts.diagnose_annex1_recall --index-version <색인> --observed-only --verify-six --out tmp/annex1_recall/after_step3_live.json

기본 입력은 검수본 data/data_evaluation/model_train_candidates_v1.jsonl의 APPROVED 표본이다.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import sys

from src.model.build_finetune_data import make_job
from src.retrieval.fusion import rrf_fuse
from src.retrieval.legal_query_expansion import STRATEGY_VERSION, legal_queries
from src.retrieval.product_applicability import RERANK_DEPTH, prioritize
from src.retrieval.search_evidence import (
    JUDGMENT_SLOTS, _legal_citation, example_ranking, initialize_search,
    citation_specificity, reserve_judgment_hits, usable_codes_for_hit,
)
from src.retrieval.annex_examples import EXAMPLES_PATH
from src.supervisor.retrieval_evidence import TOP_K, retrieval_request, search_from_retrieval
from src.supervisor.violation_codes import load_annex1_codes

LAW_K = TOP_K["LEGAL_PROVISION"]


def _pos(ids: list[str], cid: str) -> int | None:
    return ids.index(cid) + 1 if cid in ids else None


def observed_stages(laws, golds: list[str]) -> dict:
    """실제 반환 결과의 순위만 기록하고 검색을 반복하지 않는다."""
    ids = [law.chunk_id for law in laws]
    return {"gold": {gold: {"final": _pos(ids, gold)} for gold in golds},
            "final_top": [{"chunk_id": cid} for cid in ids]}


def verify_six_with_loaded_service(service) -> dict:
    """같은 모델 세션에서 기존 광고 문구 회귀 6건의 코드 지원을 잰다."""
    from scripts.run_retrieval_poc import EVAL_PATH, load_cases
    from scripts.verify_ad_copy_retrieval import evidence_metrics
    from src.supervisor.review_jobs import ReviewJob

    cases = load_cases("all", EVAL_PATH)
    cases.append({"case_id": "HONEY", "advertisement_copy": "면역력 강화, 피로회복",
                  "violation_type_code": "3"})
    rows = []
    for case in cases:
        job = ReviewJob.model_validate({"schemaVersion": "1.0", "runId": "verify-" + case["case_id"],
            "reviewId": "verify", "stage": "AI_SCREENING", "title": "광고 원문 검색 검증",
            "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "mainIngredients": [],
            "text": case["advertisement_copy"], "attachments": []})
        response = service.search_evidence(retrieval_request(job, date(2026, 12, 2)))
        measured = evidence_metrics(response, job, case)
        rows.append({"case_id": case["case_id"],
                     "expected_code_supported": measured["expected_code_supported"],
                     "agent_gate": measured["agent_gate"]})
        print(f"regression {case['case_id']} supported={measured['expected_code_supported']}", flush=True)
    return {"expected_code_cases": sum(r["expected_code_supported"] for r in rows),
            "no_evidence_cases": sum(r["agent_gate"] == "NO_EVIDENCE" for r in rows),
            "n": len(rows), "cases": rows}


def stages(bundle, row: dict, golds: list[str], subset_depth: int, annex1_codes: dict) -> dict:
    """search_evidence._search_target과 같은 단계를 다시 계산해 정답 행 위치를 잰다."""
    r = bundle.retriever
    kw = dict(scope="law", as_of_date=row["asOfDate"], date_policy="IN_FORCE", filters={})
    text, category = row["text"], row["productCategory"]
    orig = r.search(text, k=RERANK_DEPTH, **kw)
    expansions = legal_queries(text, category)
    subset_rankings = {}
    judgment = []
    if bundle.judgment_ids:
        restricted = kw | {"k": len(bundle.judgment_ids), "allowed_chunk_ids": bundle.judgment_ids}
        subset_rankings = {"original": r.search(text, **restricted)}
        for q in expansions:
            subset_rankings[q.rule] = r.search(q.text, **restricted)
        example_hits, _ = example_ranking(bundle, text, subset_rankings["original"])
        if example_hits:
            subset_rankings["examples"] = example_hits
        judgment = (rrf_fuse(subset_rankings, k=len(bundle.judgment_ids))
                    if len(subset_rankings) > 1 else subset_rankings["original"])
    ordered = prioritize(sorted(orig, key=lambda h: _legal_citation(h.source_span) is None), category)
    final = (reserve_judgment_hits(ordered, judgment, k=LAW_K, slots=JUDGMENT_SLOTS,
             codes_for_hit=lambda hit: usable_codes_for_hit(hit, annex1_codes),
             specificity_for_hit=citation_specificity)[0]
             if judgment else ordered[:LAW_K])
    orig_ids = [h.chunk_id for h in orig]
    final_ids = [h.chunk_id for h in final]
    subset_ids = [h.chunk_id for h in judgment]
    per_gold = {}
    for g in golds:
        hit = next((h for h in orig if h.chunk_id == g), None)
        comp = (hit.components or {}) if hit else {}
        per_gold[g] = {"orig": _pos(orig_ids, g), "bm25": comp.get("bm25", {}).get("rank"),
                       "dense": comp.get("dense", {}).get("rank"),
                       "exp": {name: _pos([h.chunk_id for h in hits], g)
                               for name, hits in subset_rankings.items() if name != "original"},
                       "rrf": _pos(orig_ids, g), "final": _pos(final_ids, g),
                       "subset": _pos(subset_ids, g) if subset_depth else None}
    return {"rules": [q.rule for q in expansions], "gold": per_gold,
            "final_top": [{"chunk_id": cid, "orig": _pos(orig_ids, cid)} for cid in final_ids[:LAW_K]]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", type=Path, default=Path("data/data_evaluation/model_train_candidates_v1.jsonl"),
                    help="라벨 JSONL (text, productCategory, asOfDate, decision, violationCode, evidenceIds, reviewStatus)")
    ap.add_argument("--index-version", required=True)
    ap.add_argument("--out", type=Path, default=Path("tmp/annex1_recall/run.json"))
    ap.add_argument("--subset-depth", type=int, default=1,
                    help="0이면 판정 조항 집합 순위 기록 생략 (검색은 항상 54행 안에서 직접 수행)")
    ap.add_argument("--include-unapproved", action="store_true",
                    help="APPROVED가 아닌 표본(HOLD·DRAFT)도 넣는다. 기본은 승인 표본만")
    ap.add_argument("--observed-only", action="store_true",
                    help="운영 검색을 표본당 한 번만 호출하고 실제 반환 순위만 기록")
    ap.add_argument("--verify-six", action="store_true",
                    help="같은 모델 세션에서 기존 6건 코드 지원 회귀 평가")
    ap.add_argument("--no-examples", action="store_true", help="같은 색인에서 예시 없는 기준선 측정")
    args = ap.parse_args(argv)

    rows = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not args.include_unapproved:
        rows = [row for row in rows if row.get("reviewStatus") == "APPROVED"]
    service = initialize_search(args.index_version, retriever="fused", graph_expansion=False,
                                use_examples=not args.no_examples)
    bundle = service._bundle(args.index_version)
    annex1 = load_annex1_codes()
    records, occupancy = [], Counter()
    by_code = defaultdict(lambda: [0, 0])
    example_file = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    targets = example_file.get("candidateTargets", example_file["targets"])
    target_counts = {cid: {"all": 0, "suitable": 0, "other_law_item": 0} for cid in targets}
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
                  else stages(bundle, row, golds, args.subset_depth, annex1))}
        records.append(rec)
        returned_law = {e.chunk_id for e in laws}
        for cid, counts in target_counts.items():
            if cid not in returned_law:
                continue
            counts["all"] += 1
            if row.get("decision") == "SUITABLE":
                counts["suitable"] += 1
            elif code and not str(code).startswith(str(targets[cid]["lawItem"])):
                counts["other_law_item"] += 1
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
        "example_target_counts": target_counts,
    }
    if args.verify_six:
        reg = verify_six_with_loaded_service(service)
        summary["regression"] = {key: value for key, value in reg.items() if key != "cases"}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "records": records,
                                    **({"regression_cases": reg["cases"]} if args.verify_six else {})},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    json.dump(summary, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
