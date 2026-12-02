"""Compare raw, current-priority and expanded retrieval on actual ad copy.

Run: python -m scripts.verify_ad_copy_retrieval --retriever bm25
For a complete dense index: add --retriever fused --index-version VERSION.
No external judge, backend, DB or network is used. JUDGE_REACHED only means
the Agent's pre-judge evidence gate passed; it does not measure verdict accuracy.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
from datetime import date, datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import threading

from scripts.eval_provenance import overlapping_ids, rank_metrics, run_provenance
from scripts.run_retrieval_poc import EVAL_PATH, load_cases
from scripts.verify_violation_labels import LABEL_PATH
from src.retrieval.bm25_retriever import BM25Retriever, ROOT, file_sha256
from src.retrieval.dense_index import INDEX_ROOT
from src.retrieval.legal_query_expansion import STRATEGY_VERSION, legal_queries
from src.retrieval.product_applicability import RERANK_DEPTH, prioritize
from src.retrieval.search_evidence import EvidenceSearchService, _Bundle
from src.supervisor.fixed_review import evaluate_search
from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval
from src.supervisor.review_jobs import ReviewJob


class BaselineService(EvidenceSearchService):
    """Replay pre-expansion algorithms using exactly the same loaded bundle."""
    raw = False

    def _search_target(self, bundle, parsed, target, query):
        k = parsed.topK[target]
        with bundle.encoder_lock:
            hits = bundle.retriever.search(query, k=k if self.raw else max(k, RERANK_DEPTH),
                scope="law" if target == "LEGAL_PROVISION" else "reference",
                as_of_date=parsed.asOfDate, date_policy=parsed.datePolicy, filters=parsed.filters)
        if not self.raw:
            hits = prioritize(hits, parsed.product.productCategory)
        return [replace(hit, rank=i) for i, hit in enumerate(hits[:k], 1)]


class JudgeReached(Exception):
    pass


def evidence_metrics(response, job, expected):
    evidence = search_from_retrieval(response.model_dump(mode="json"), job)

    def judge(*_):
        raise JudgeReached

    try:
        outcome = evaluate_search(job, evidence, judge).get("error", {}).get("code")
    except JudgeReached:
        outcome = "JUDGE_REACHED"
    laws = [r for r in evidence.results if r.evidence_type == "LEGAL_PROVISION"]
    expected_ids = set(expected.get("answer", {}).get("relevant_chunk_ids", []))
    allowed_ids = set(expected.get("answer", {}).get("allowed_answer_chunk_ids", []))
    expected_code = expected["violation_type_code"]
    # Q04/Q05 annotate reference cases. Exact, allowed and legal code support
    # must remain distinct; finding a fallback law is not an exact-case hit.
    return {
        "agent_gate": outcome,
        "has_citation": any(r.citation for r in laws),
        "exact_annotation_hit": any(r.chunk_id in expected_ids for r in evidence.results),
        "exact_legal_annotation_hit": any(r.chunk_id in expected_ids for r in laws),
        "allowed_answer_hit": any(r.chunk_id in allowed_ids for r in evidence.results),
        "expected_code_supported": any(expected_code in r.allowed_codes for r in laws),
        "code_support_rank": next((i for i, r in enumerate(laws, 1) if expected_code in r.allowed_codes), None),
        "legal_results": [{"chunk_id": r.chunk_id, "title": r.document_title,
            "citation": r.citation, "allowed_codes": r.allowed_codes, "quote": r.quote} for r in laws],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retriever", choices=("bm25", "dense", "fused"), default="bm25")
    parser.add_argument("--index-root", type=Path, default=INDEX_ROOT)
    parser.add_argument("--index-version")
    parser.add_argument("--as-of-date", default="2026-12-02")
    parser.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    parser.add_argument("--label-path", type=Path, default=LABEL_PATH)
    parser.add_argument("--out", type=Path, default=ROOT / "data/data_evaluation/retrieval_poc_runs/ad_copy_legal_verification_20261202.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR)
    as_of = date.fromisoformat(args.as_of_date)
    service = EvidenceSearchService(index_root=args.index_root, retriever=args.retriever if args.retriever != "bm25" else "dense")
    if args.retriever == "bm25":
        retriever = BM25Retriever.from_store(use_cache=False)
        with (ROOT / "data/document_registry.csv").open(encoding="utf-8-sig", newline="") as f:
            registry = {r["document_id"]: r for r in csv.DictReader(f)}
        bundle = _Bundle("bm25-diagnostic-" + retriever.meta["chunk_sha256"][:12], None, retriever,
                         {c["chunk_id"]: c for c in retriever.chunks}, registry, threading.RLock())
    else:
        service.initialize(args.index_version)
        bundle = service._bundle(args.index_version)
    # Freeze the same in-memory corpus and metadata for all three strategies.
    service._bundle = lambda _: bundle
    raw, baseline = BaselineService(), BaselineService()
    raw.raw = True
    raw._bundle = baseline._bundle = lambda _: bundle
    cases = load_cases("all", args.eval_path)
    cases.append({"case_id": "HONEY", "advertisement_copy": "면역력 강화, 피로회복",
                  "violation_type_code": "3"})
    with args.label_path.open(encoding="utf-8") as source:
        labels = [item for item in map(json.loads, source) if item.get("sample_id")]
    rows = []
    for case in cases:
        job = ReviewJob.model_validate({"schemaVersion": "1.0", "runId": "verify-" + case["case_id"],
            "reviewId": "verify", "stage": "AI_SCREENING", "title": "광고 원문 검색 검증",
            "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "mainIngredients": [],
            "text": case["advertisement_copy"], "attachments": []})
        request = retrieval_request(job, as_of)
        entry = {"case_id": case["case_id"], "request": request,
                 "same_copy_as_labels": overlapping_ids(case["advertisement_copy"], labels, "sample_id", "advertisement_copy"),
                 "derived_queries": [vars(q) for q in legal_queries(job.text, job.product_category)]}
        for name, engine in (("raw", raw), ("priority_baseline", baseline), ("expanded", service)):
            result = engine.search_evidence(request)
            entry[name] = evidence_metrics(result, job, case)
            if name == "expanded":
                assert result.model_dump() == engine.search_evidence(request).model_dump(), "Non-deterministic retrieval"
                entry["response"] = result.model_dump(mode="json")
                for row in result.results:
                    chunk = bundle.chunks[row.chunkId]
                    assert row.quote == chunk["text"] and row.source.path == chunk["source_path"]
                    assert row.quote[row.quoteStartOffset:row.quoteEndOffset] == row.quote
        assert request["claim"]["text"] == case["advertisement_copy"]
        rows.append(entry)
        print(case["case_id"], " | ".join(f"{n}: {entry[n]['agent_gate']}, code={entry[n]['expected_code_supported']}"
              for n in ("raw", "priority_baseline", "expanded")), flush=True)
    summary = {name: {"citation_cases": sum(r[name]["has_citation"] for r in rows),
        "expected_code_cases": sum(r[name]["expected_code_supported"] for r in rows),
        "no_evidence_cases": sum(r[name]["agent_gate"] == "NO_EVIDENCE" for r in rows),
        **rank_metrics(r[name]["code_support_rank"] for r in rows)}
        for name in ("raw", "priority_baseline", "expanded")}
    report = {"run_at": datetime.now(timezone.utc).isoformat(), "strategy": STRATEGY_VERSION,
        "retriever": args.retriever, "index_version": bundle.version, "chunk_count": len(bundle.chunks),
        "index_metadata": bundle.retriever.meta, "as_of_date": args.as_of_date, "date_policy": "IN_FORCE",
        "eval_sha256": file_sha256(args.eval_path),
        "provenance": run_provenance(index_version=bundle.version, files={"eval": args.eval_path, "labels": args.label_path}),
        "independent_cases": sum(not r["same_copy_as_labels"] for r in rows),
        "implementation_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in (
            "src/retrieval/search_evidence.py", "src/retrieval/legal_query_expansion.py", "src/retrieval/product_applicability.py")},
        "limitations": ["JUDGE_REACHED is not a verdict accuracy measurement.",
            "All cases explicitly use GENERAL_FOOD.",
            "A BM25 run does not validate a full Dense/Fused deployment.",
            "Exact annotation, allowed-answer ID hits and legal code support are separate metrics; Q04/Q05 annotate reference cases.",
            "Cases whose same_copy_as_labels is non-empty repeat a label-set ad copy; do not add them to label results as independent samples."],
        "summary": summary, "cases": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    print(args.out)
    return 0 if summary["expanded"]["expected_code_cases"] == len(rows) and summary["expanded"]["no_evidence_cases"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
