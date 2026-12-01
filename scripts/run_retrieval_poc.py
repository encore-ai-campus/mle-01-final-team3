"""검색기 최소 경로 PoC: 평가셋 문항 → BM25 근거 조회 → 출처 확인 → 실행 기록 저장.

사용:
  python -m scripts.run_retrieval_poc --case Q01
  python -m scripts.run_retrieval_poc --case Q01 --k 10 --no-cache
  python -m scripts.run_retrieval_poc --case Q01 --scope law   # 법령 원문만

판정(evaluation_rule 기준):
  strict  : relevant_chunk_ids 가 top-k 에 있음
  lenient : strict 이거나, allowed_answer_chunk_ids 가 top-k 에 있거나,
            top-k 청크 본문(공백 제거)에 정답 citation(공백 제거)이 들어 있음
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from src.retrieval.bm25_retriever import ROOT, SCOPES, BM25Retriever, SearchHit

EVAL_PATH = ROOT / "data" / "data_evaluation" / "검색_평가셋_5건.jsonl"
RUN_DIR = ROOT / "data" / "data_evaluation" / "retrieval_poc_runs"
K_VALUES = (1, 3, 5, 10)


def _ns(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "")


def load_case(case_id: str, path: Path = EVAL_PATH) -> dict:
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("record_type") == "search_evaluation_case" and rec.get("case_id") == case_id:
                return rec
    raise SystemExit(f"{path} 에 case_id={case_id} 문항이 없다")


def judge(hits: list[SearchHit], case: dict) -> dict:
    ans = case["answer"]
    relevant = set(ans.get("relevant_chunk_ids") or [])
    allowed = set(ans.get("allowed_answer_chunk_ids") or [])
    citation = _ns(ans.get("citation"))

    per_hit = []
    for h in hits:
        reasons = []
        if h.chunk_id in relevant:
            reasons.append("relevant_chunk_id")
        if h.chunk_id in allowed:
            reasons.append("allowed_answer_chunk_id")
        if citation and citation in _ns(h.text):
            reasons.append("citation_in_text")
        per_hit.append(reasons)

    def first_rank(pred) -> int | None:
        return next((h.rank for h, r in zip(hits, per_hit) if pred(r)), None)

    strict_rank = first_rank(lambda r: "relevant_chunk_id" in r)
    lenient_rank = first_rank(bool)
    return {
        "strict_first_rank": strict_rank,
        "lenient_first_rank": lenient_rank,
        "strict": {f"Hit@{k}": int(strict_rank is not None and strict_rank <= k) for k in K_VALUES},
        "lenient": {f"Hit@{k}": int(lenient_rank is not None and lenient_rank <= k) for k in K_VALUES},
        "match_reasons": {h.chunk_id: r for h, r in zip(hits, per_hit) if r},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", default="Q01")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    ap.add_argument("--out-dir", type=Path, default=RUN_DIR)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--scope", choices=SCOPES, default="all",
                    help="all=전체, law=법률·시행령·시행규칙·고시 원문, reference=해설서·사례 등")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    case = load_case(args.case, args.eval_path)

    t0 = time.perf_counter()
    retriever = BM25Retriever.from_store(use_cache=not args.no_cache)
    t_index = time.perf_counter() - t0

    retriever.tokenizer("워밍업")  # Kiwi 모델 지연 로딩이 검색 시간에 섞이지 않게
    t1 = time.perf_counter()
    hits = retriever.search(case["query"], k=max(args.k, max(K_VALUES)), scope=args.scope)
    t_search = time.perf_counter() - t1
    verdict = judge(hits, case)
    ans = case["answer"]
    verdict["expected_chunk_ranks"] = retriever.rank_of(
        case["query"], [*(ans.get("relevant_chunk_ids") or []), *(ans.get("allowed_answer_chunk_ids") or [])], scope=args.scope)

    now = datetime.now(timezone.utc)
    record = {
        "run_type": "retrieval_poc",
        "run_at": now.isoformat(timespec="seconds"),
        "retriever": "BM25Okapi(rank_bm25) + Kiwi",
        "index": retriever.meta,
        "scope": args.scope,
        "scope_chunk_count": retriever.scope_size(args.scope),
        "eval_set": args.eval_path.resolve().relative_to(ROOT).as_posix(),
        "case_id": case["case_id"],
        "query": case["query"],
        "query_tokens": retriever.tokenizer(case["query"]),
        "expected": {
            "legal_provision": case["answer"].get("legal_provision"),
            "relevant_chunk_ids": case["answer"].get("relevant_chunk_ids"),
            "allowed_answer_chunk_ids": case["answer"].get("allowed_answer_chunk_ids"),
            "citation": case["answer"].get("citation"),
        },
        "verdict": verdict,
        "timing_sec": {"index": round(t_index, 2), "search": round(t_search, 3)},
        "results": [h.to_dict() for h in hits],
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / f"{case['case_id']}_{args.scope}_{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[{case['case_id']}] scope={args.scope} ({retriever.scope_size(args.scope)}건)  {case['query']}")
    print(f"  색인 {retriever.meta['chunk_count']}건 ({t_index:.1f}s, cache_hit={retriever.meta['cache_hit']})"
          f" · 검색 {t_search * 1000:.0f}ms")
    print(f"  기대 근거: {case['answer'].get('legal_provision')}  {case['answer'].get('relevant_chunk_ids')}")
    for h in hits:
        mark = ",".join(verdict["match_reasons"].get(h.chunk_id, [])) or "-"
        print(f"  {h.rank:>2}. {h.score:7.3f}  {h.chunk_id}  [{h.document_title} | {h.source_span}]  ({mark})")
        print(f"      출처: {h.source_path}")
        print(f"      {h.snippet[:100]}")
    print(f"  strict  첫 정답 순위={verdict['strict_first_rank']}  {verdict['strict']}")
    print(f"  lenient 첫 정답 순위={verdict['lenient_first_rank']}  {verdict['lenient']}")
    print(f"  기대 청크 전체 순위: {verdict['expected_chunk_ranks']}")
    print(f"  실행 기록: {out.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
