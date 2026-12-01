"""검색기 PoC: 평가셋 문항 → BM25 근거 조회 → 출처 확인 → 실행 기록 저장.

사용:
  python -m scripts.run_retrieval_poc --case Q01                       # 한 문항, 상세 출력
  python -m scripts.run_retrieval_poc --case Q01 --scope law           # 법령 원문만
  python -m scripts.run_retrieval_poc --case Q01 --scope law --current on   # 법령 중 현행만
  python -m scripts.run_retrieval_poc --case all --scope all,law --current both   # 전체 문항 × 조건 요약표

옵션:
  --scope   all | law | reference, 쉼표로 여러 개
  --current off(기본) | on | both. on 은 과거·시행예정 문서를 뺀다(data/document_status.csv 필요)

판정(evaluation_rule 기준):
  strict  : relevant_chunk_ids 가 top-k 에 있음
  lenient : strict 이거나, allowed_answer_chunk_ids 가 top-k 에 있거나,
            top-k 청크 본문(공백 제거)에 정답 citation(공백 제거)이 들어 있음
실행 기록은 조건이 몇 개든 파일 하나(data/data_evaluation/retrieval_poc_runs/)에 남는다.
"""
from __future__ import annotations

import argparse
import hashlib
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
CURRENT_CHOICES = {"off": (False,), "on": (True,), "both": (False, True)}


def _ns(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "")


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def load_cases(case: str, path: Path = EVAL_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        cases = [r for r in map(json.loads, fh) if r.get("record_type") == "search_evaluation_case"]
    if case != "all":
        cases = [c for c in cases if c.get("case_id") == case]
    if not cases:
        raise SystemExit(f"{path} 에 case_id={case} 문항이 없다")
    return cases


def load_case(case_id: str, path: Path = EVAL_PATH) -> dict:
    return load_cases(case_id, path)[0]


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


def variant_label(scope: str, current_only: bool) -> str:
    return f"{scope}+current" if current_only else scope


def run_case(retriever, case: dict, *, k: int, scope: str, current_only: bool,
             as_of_date=None, date_policy=None) -> dict:
    t = time.perf_counter()
    filters = dict(scope=scope, current_only=current_only, as_of_date=as_of_date, date_policy=date_policy)
    hits = retriever.search(case["query"], k=max(k, max(K_VALUES)), **filters)
    elapsed = time.perf_counter() - t
    verdict = judge(hits, case)
    ans = case["answer"]
    verdict["expected_chunk_ranks"] = retriever.rank_of(
        case["query"], [*(ans.get("relevant_chunk_ids") or []), *(ans.get("allowed_answer_chunk_ids") or [])],
        **filters)
    diagnostics = {"Q02": "426e03491e10c123:B001:R025", "Q03": "426e03491e10c123:B001:R012"}
    if case["case_id"] in diagnostics:
        verdict["diagnostic_chunk_ranks"] = retriever.rank_of(case["query"], [diagnostics[case["case_id"]]], **filters)
    return {
        "case_id": case["case_id"],
        "query_type": case.get("query_type"),
        "query": case["query"],
        "query_tokens": retriever.tokenizer(case["query"]) if isinstance(retriever, BM25Retriever) else None,
        "expected": {
            "legal_provision": ans.get("legal_provision"),
            "relevant_chunk_ids": ans.get("relevant_chunk_ids"),
            "allowed_answer_chunk_ids": ans.get("allowed_answer_chunk_ids"),
        },
        "verdict": verdict,
        "search_ms": round(elapsed * 1000, 1),
        "results": [h.to_dict() for h in hits],
        "_hits": hits,  # 출력용, 저장 전 제거
    }


def summarize(case_runs: list[dict]) -> dict:
    n = len(case_runs)
    out = {"n": n}
    for mode in ("strict", "lenient"):
        out[mode] = {f"Hit@{k}": round(sum(r["verdict"][mode][f"Hit@{k}"] for r in case_runs) / n, 3)
                     for k in K_VALUES}
    return out


def _print_detail(run: dict) -> None:
    v = run["verdict"]
    print(f"  기대 근거: {run['expected']['legal_provision']}  {run['expected']['relevant_chunk_ids']}")
    for h in run["_hits"]:
        mark = ",".join(v["match_reasons"].get(h.chunk_id, [])) or "-"
        print(f"  {h.rank:>2}. {h.score:7.3f}  {h.chunk_id}  [{h.document_title} | {h.source_span}]"
              f"  <{h.doc_status or '-'}>  ({mark})")
        print(f"      출처: {h.source_path}")
        print(f"      {h.snippet[:100]}")
    print(f"  strict  첫 정답 순위={v['strict_first_rank']}  {v['strict']}")
    print(f"  lenient 첫 정답 순위={v['lenient_first_rank']}  {v['lenient']}")
    print(f"  기대 청크 전체 순위: {v['expected_chunk_ranks']}")


def _fmt_hits(h: dict) -> str:
    return " ".join(f"@{k}={h[f'Hit@{k}']}" for k in K_VALUES)


def main(argv: list[str] | None = None) -> int:
    from src.retrieval.dense_index import DenseRetriever
    from src.retrieval.fusion import FusedRetriever
    from src.retrieval.document_status import temporal_status, parse_date

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", default="Q01", help="case_id 또는 all")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    ap.add_argument("--out-dir", type=Path, default=RUN_DIR)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--scope", default="all")
    ap.add_argument("--current", choices=sorted(CURRENT_CHOICES), default=None)
    ap.add_argument("--retriever", default=None, help="bm25,dense,fused (default bm25)")
    ap.add_argument("--dense-index", type=Path)
    ap.add_argument("--as-of-date")
    ap.add_argument("--date-policy", choices=["IN_FORCE", "FUTURE_PRECHECK"])
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.k <= 0:
        ap.error("k must be positive")
    if bool(args.as_of_date) != bool(args.date_policy):
        ap.error("--as-of-date and --date-policy must be provided together")
    if args.date_policy and args.current is not None:
        ap.error("--current cannot be combined with date policy")
    if args.as_of_date:
        try:
            parse_date(args.as_of_date)
        except ValueError as exc:
            ap.error(str(exc))
    scopes = [s.strip() for s in args.scope.split(",") if s.strip()]
    names = [s.strip() for s in (args.retriever or "bm25").split(",") if s.strip()]
    if not scopes or any(s not in SCOPES for s in scopes):
        ap.error(f"invalid scope: {scopes}")
    if not names or len(set(names)) != len(names) or any(n not in ("bm25", "dense", "fused") for n in names):
        ap.error(f"invalid retriever selection: {names}")
    cases = load_cases(args.case, args.eval_path)
    variants = [(name, scope, current) for name in names for scope in scopes
                for current in CURRENT_CHOICES[args.current or "off"]]
    t0 = time.perf_counter()
    retrievers = {}
    # Whenever Dense is involved, all compared indexes use its exact snapshot.
    if args.dense_index is not None or any(n in ("dense", "fused") for n in names):
        dense = DenseRetriever.load(args.dense_index) if args.dense_index is not None else DenseRetriever.latest()
        retrievers["dense"] = dense
        if "bm25" in names or "fused" in names:
            fused = FusedRetriever.from_dense(dense)
            retrievers.update(bm25=fused.bm25, fused=fused)
    else:
        retrievers["bm25"] = BM25Retriever.from_store(use_cache=not args.no_cache)
    if "bm25" in retrievers:
        retrievers["bm25"].tokenizer("워밍업")
    t_index = time.perf_counter()-t0
    detail = len(cases) == 1 and len(variants) == 1
    print(f"평가셋 {_rel(args.eval_path)} · 문항 {len(cases)}건 · 조건 {len(variants)}개 · 적재 {t_index:.1f}s")
    variant_records = []
    for name, scope, current_only in variants:
        retriever = retrievers[name]
        if args.date_policy:
            label = f"{name}:{scope}+{args.date_policy}@{args.as_of_date}"
        else:
            label = variant_label(scope, current_only)
            if args.retriever is not None:
                label = f"{name}:{label}"
        kw = dict(as_of_date=args.as_of_date, date_policy=args.date_policy)
        size = retriever.scope_size(scope, current_only, **kw)
        unknown = None
        if args.date_policy:
            from src.retrieval.bm25_retriever import candidate_indices
            indices = candidate_indices(retriever.chunks, retriever.statuses, scope, current_only,
                                        temporal_metadata=retriever.temporal_metadata, **kw)
            unknown = sum(temporal_status({**retriever.temporal_metadata.get(retriever.chunks[i].get("document_id", ""), {}),
                                          **{k: retriever.chunks[i][k] for k in ("effective_from", "effective_to", "validity_verified", "temporal_conflict")
                                             if k in retriever.chunks[i]}}, args.as_of_date) == "UNKNOWN" for i in indices)
        print(f"\n== {label} (후보 {size}건, UNKNOWN={unknown})")
        runs = []
        for case in cases:
            run = run_case(retriever, case, k=args.k, scope=scope, current_only=current_only, **kw)
            runs.append(run)
            if detail:
                print(f"[{case['case_id']}] {case['query']}")
                _print_detail(run)
            else:
                ranks = {cid: (r or {}).get("rank") for cid, r in run["verdict"]["expected_chunk_ranks"].items()}
                print(f"[{case['case_id']}] strict={run['verdict']['strict_first_rank']} expected={ranks}")
        variant_records.append({"variant": label, "retriever": name, "scope": scope, "current_only": current_only,
                                "as_of_date": args.as_of_date, "date_policy": args.date_policy,
                                "unknown_candidate_count": unknown, "candidate_chunk_count": size,
                                "summary": summarize(runs),
                                "cases": [{k:v for k,v in run.items() if k != "_hits"} for run in runs]})
    print("\n== 요약 (평균 Hit@k)")
    for vr in variant_records:
        print(f"  {vr['variant']:<24} strict {_fmt_hits(vr['summary']['strict'])} lenient {_fmt_hits(vr['summary']['lenient'])}")
    now = datetime.now(timezone.utc)
    record = {"run_type": "retrieval_poc", "run_at": now.isoformat(timespec="seconds"), "retriever": names,
              "index": {n: retrievers[n].meta for n in names},
              "eval_set": {"path": _rel(args.eval_path), "sha256": hashlib.sha256(args.eval_path.read_bytes()).hexdigest(),
                           "case_ids": [c["case_id"] for c in cases]},
              "k": max(args.k, max(K_VALUES)), "timing_sec": {"index": round(t_index, 2)},
              "summary": {vr["variant"]: vr["summary"] for vr in variant_records}, "variants": variant_records}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    case_part = cases[0]["case_id"] if len(cases) == 1 else "all"
    var_part = variant_records[0]["variant"] if len(variants) == 1 else "multi"
    # Colons are illegal in Windows filenames, while labels in JSON retain them.
    var_part = re.sub(r'[<>:"/\\|?*]', "-", var_part)
    out = args.out_dir / f"{case_part}_{var_part}_{now.strftime('%Y%m%dT%H%M%S%fZ')}.json"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n실행 기록: {_rel(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
