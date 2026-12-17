"""복합 광고 문구 질의 분해 + 같은 질의의 2·3·5홉 정확도·시간 비교.

같은 질의·색인·기준일·전략으로 운영 검색(search_evidence)을 한 번 돌리고, 법령 결과 뒤에 홉별 조항을 덧붙여 잰다.
  2홉: 운영 검색 법령 결과 그대로(짝 조항 포함).
       주의: guarded_v11 이후 전략(기본 guarded_v17 포함)은 인용 조항 1개를 이미 덧붙인다(_attach_reference).
       그래서 2홉에서도 참고 조항을 찾을 수 있고, 3홉은 '나머지 인용 조항'을 더하는 효과를 잰다.
       guarded_v8은 인용을 덧붙이지 않아 순수 2홉이지만, 4-다·4-라 별표 행을 거의 못 찾아 3홉 출발점이 없다.
  3홉: + 인용 조항(REFERENCES), 출발 조항마다 --ref-cap개
  5홉: + 인용 조항과 같은 법령 문서의 다른 조항, 질의와 가까운 순 --sibling-cap개
홉 정의: src/retrieval/hop_expansion.py

지표
  정확도: score_search_eval_100.score_ranking (strict·lenient Hit@K, Recall@K, MRR, 필수 근거 확보율)
          + recallAll(응답 전체에서 찾은 필수 근거 비율). 홉 조항은 뒤에 붙어 상위 K를 바꾸지 못하므로 함께 본다.
  참고 조항 찾음: answer.reference_chunk_ids(시행령 제2조 해당 호) 중 하나라도 응답에 있으면 1. 점수와 별도.
  시간: 2홉 = 운영 검색 시간, 3홉 = 2홉 + 인용 조회, 5홉 = 3홉 + 같은 문서 조회·순위 매기기.
분해: src/retrieval/query_decomposition.py (성분 사전 = 그래프 Ingredient 이름 + 평가셋 제품 정보 원료)
질의 방식(--query-mode)
  full: 광고 문구 전체로 운영 검색 한 번(기본).
  decomposed: full 결과에 더해 분해한 부분 질의(효능 구절, 표현 문장)마다 법령 검색(fused, 전략 규칙 없음,
              상위 --sub-k)을 하고, RRF로 합친다. 순위가 바뀔 수 있다. 시간에는 부분 질의 검색 시간이 더해진다.
              부분 질의는 전략 규칙·LLM을 거치지 않으므로 모델 API를 더 부르지 않는다.

그래프는 기본으로 로컬 kgeval(NEO4J_LOCAL_*)을 쓴다. 기본 전략 guarded_v17은 모델 API를 부르지 않는다
(guarded_v17_llm을 주면 LLM을 부른다).

  uv run python -m scripts.compare_hop_depth --index-version <색인> --as-of-date 2026-12-15 \\
      --out-dir data/data_evaluation/hop_compare/<실행이름> [--limit 3]
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import logging
import os
from pathlib import Path
import statistics
import time

from dotenv import load_dotenv

from scripts.score_search_eval_100 import K_VALUES, _percentile, evidence_units, score_ranking
from src.retrieval.bm25_retriever import ROOT, file_sha256
from src.retrieval.hop_expansion import DEFAULT_REF_CAP, DEFAULT_SIBLING_CAP, HOPS, expand_hops
from src.retrieval.query_decomposition import decompose, ingredient_lexicon, merge_rankings, sub_queries
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.review_jobs import ReviewJob

EVAL_PATH = ROOT / "data" / "data_evaluation" / "search_eval_ad_78.jsonl"
INGREDIENT_NAMES = "MATCH (i:Ingredient) WHERE i.name IS NOT NULL RETURN DISTINCT i.name AS name"
INGREDIENT_CLAIMS = """
UNWIND $names AS name
MATCH (i:Ingredient {name: name})-[:HAS_CLAIM]->(f:FunctionalClaim)
RETURN name, count(DISTINCT f) AS claims
"""


def load_cases(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if r.get("record_type") == "search_evaluation_case"]


def recall_all(case: dict, ranking: list[tuple[str, str]]) -> float:
    """응답 전체(순위 제한 없음)에서 찾은 필수 근거 단위 비율 (strict)."""
    ids = {cid for cid, _ in ranking}
    units = evidence_units(case)
    return round(sum(bool(u["relevant"] & ids) for u in units) / len(units), 4) if units else 0.0


def reference_found(case: dict, ranking: list[tuple[str, str]]) -> int | None:
    refs = set((case.get("answer") or {}).get("reference_chunk_ids") or [])
    if not refs:
        return None
    return int(bool(refs & {cid for cid, _ in ranking}))


def graph_runner(driver, database: str):
    from neo4j import READ_ACCESS

    def run(query: str, ids: list[str]) -> list[dict]:
        with driver.session(database=database, default_access_mode=READ_ACCESS) as session:
            return [r.data() for r in session.run(query, ids=ids)]
    return run


def summarize(rows: list[dict]) -> dict:
    out = {}
    for hop in HOPS:
        key = f"hop{hop}"
        scored = [r[key] for r in rows]
        secs = [s["seconds"] for s in scored]
        refs = [s["referenceFound"] for s in scored if s["referenceFound"] is not None]
        out[key] = {
            **{f"strict{m}@{k}": round(statistics.mean(s["score"]["strict"][f"{m}@{k}"] for s in scored), 4)
               for m in ("Hit", "Recall") for k in K_VALUES},
            "strictMRR": round(statistics.mean(s["score"]["strict"]["MRR"] for s in scored), 4),
            "lenientHit@5": round(statistics.mean(s["score"]["lenient"]["Hit@5"] for s in scored), 4),
            "allRequiredFound": round(statistics.mean(s["score"]["strict"]["allRequiredFound"] for s in scored), 4),
            "recallAll": round(statistics.mean(s["recallAll"] for s in scored), 4),
            "referenceFound": f"{sum(refs)}/{len(refs)}" if refs else "0/0",
            "meanResponseSize": round(statistics.mean(s["responseSize"] for s in scored), 2),
            "meanAdded": round(statistics.mean(s["added"] for s in scored), 2),
            "meanSeconds": round(statistics.mean(secs), 3), "p50Seconds": _percentile(secs, 0.5),
            "p95Seconds": _percentile(secs, 0.95),
        }
    return out


def tables_markdown(rows: list[dict], summary: dict, config: dict) -> str:
    lines = [f"# 복합 문구 질의 분해 · 2·3·5홉 비교 ({config['evalSet']}, {len(rows)}건)", "",
             f"- 색인 `{config['indexVersion']}` · 전략 `{config['legalStrategy']}` · 기준일 {config['asOfDate']}"
             f" · 그래프 `{config['graphDatabase']}` · 3홉 상한 {config['refCap']} · 5홉 상한 {config['siblingCap']}"
             f" · 질의 방식 `{config.get('queryMode', 'full')}`", "",
             "## 1. 홉별 요약", "",
             "| 홉 | strict Hit@5 | strict Recall@10 | MRR | 필수 근거 확보율 | 응답 전체 재현율 | 참고 조항 찾음 | 평균 응답 수 | 평균 추가 | 평균 시간(초) | p95(초) |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for hop in HOPS:
        s = summary[f"hop{hop}"]
        lines.append(f"| {hop}홉 | {s['strictHit@5']} | {s['strictRecall@10']} | {s['strictMRR']} | {s['allRequiredFound']} | "
                     f"{s['recallAll']} | {s['referenceFound']} | {s['meanResponseSize']} | {s['meanAdded']} | "
                     f"{s['meanSeconds']} | {s['p95Seconds']} |")
    lines += ["", "## 2. 질의별 분해 결과", "", "| case | 대표 코드 | 광고 문구 | 성분 | 효능 | 표현 |", "|---|---|---|---|---|---|"]
    esc = lambda v: str(v).replace("|", "\\|")
    for r in rows:
        d = r["decomposition"]
        lines.append(f"| {r['caseId']} | {r['code']} | {esc(r['query'])} | {esc(', '.join(d['ingredients']) or '-')} | "
                     f"{esc(' / '.join(d['effects']) or '-')} | {esc(', '.join(d['expressions']) or '-')} |")
    lines += ["", "## 3. 질의별 홉 비교", "",
              "| case | 2홉 재현율 | 2홉 초 | 3홉 재현율 | 3홉 추가 | 3홉 초 | 5홉 재현율 | 5홉 추가 | 5홉 초 | 참고 조항(2/3/5) |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        ref = "/".join("-" if r[f"hop{h}"]["referenceFound"] is None else str(r[f"hop{h}"]["referenceFound"]) for h in HOPS)
        lines.append(f"| {r['caseId']} | {r['hop2']['recallAll']} | {r['hop2']['seconds']} | {r['hop3']['recallAll']} | "
                     f"{r['hop3']['added']} | {r['hop3']['seconds']} | {r['hop5']['recallAll']} | {r['hop5']['added']} | "
                     f"{r['hop5']['seconds']} | {ref} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    parser.add_argument("--index-version", required=True)
    parser.add_argument("--as-of-date", required=True)
    parser.add_argument("--legal-strategy", default="guarded_v17")
    parser.add_argument("--ref-cap", type=int, default=DEFAULT_REF_CAP)
    parser.add_argument("--sibling-cap", type=int, default=DEFAULT_SIBLING_CAP)
    parser.add_argument("--graph-database", default="kgeval")
    parser.add_argument("--query-mode", choices=("full", "decomposed"), default="full")
    parser.add_argument("--sub-k", type=int, default=5, help="decomposed: 부분 질의마다 가져올 법령 조항 수")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="앞에서부터 이 수만 (시험 실행)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    if (args.out_dir / "summary.json").exists():
        raise FileExistsError(args.out_dir / "summary.json")
    # .env보다 먼저 정한다(load_dotenv는 있는 값을 덮지 않는다). score_search_eval_100 기본값과 같은 numpy 색인
    os.environ["DENSE_VECTOR_BACKEND"] = "numpy"
    load_dotenv(args.env_file, override=False)
    # 운영 그래프 확장(2홉 짝 조항)과 홉 확장 모두 같은 로컬 그래프를 보게 한다
    for suffix in ("URI", "USER", "PASSWORD"):
        value = os.environ.get("NEO4J_LOCAL_" + suffix)
        if not value:
            raise ValueError("missing local Neo4j configuration: NEO4J_LOCAL_" + suffix)
        os.environ["SEARCH_GRAPH_NEO4J_" + suffix] = value
    os.environ["SEARCH_GRAPH_NEO4J_DATABASE"] = args.graph_database
    os.environ["SEARCH_RETRIEVER"] = "fused"

    from neo4j import GraphDatabase
    from src.retrieval.search_evidence import initialize_search

    cases = load_cases(args.eval_path)[: args.limit]
    if not cases:
        raise ValueError("no evaluation cases")
    as_of = date.fromisoformat(args.as_of_date)
    started = time.perf_counter()
    service = initialize_search(args.index_version, graph_expansion=True, legal_strategy=args.legal_strategy,
                                retriever="fused")
    init_seconds = round(time.perf_counter() - started, 1)
    if service.graph is None:
        raise RuntimeError("graph expansion is off; 2홉 비교에는 그래프가 필요하다")
    bundle = service._bundle(service._default_version)
    driver = GraphDatabase.driver(os.environ["NEO4J_LOCAL_URI"],
                                  auth=(os.environ["NEO4J_LOCAL_USER"], os.environ["NEO4J_LOCAL_PASSWORD"]))
    run = graph_runner(driver, args.graph_database)
    from neo4j import READ_ACCESS
    with driver.session(database=args.graph_database, default_access_mode=READ_ACCESS) as session:
        graph_names = [r["name"] for r in session.run(INGREDIENT_NAMES)]
    lexicon = ingredient_lexicon(graph_names)

    rows = []
    try:
        for count, case in enumerate(cases, 1):
            text = case["query"]
            facts = case.get("product_facts") or {}
            decomposition = decompose(text, lexicon, facts.get("ingredients") or [])
            claims = {}
            if decomposition.ingredients:
                with driver.session(database=args.graph_database, default_access_mode=READ_ACCESS) as session:
                    claims = {r["name"]: r["claims"] for r in session.run(INGREDIENT_CLAIMS,
                                                                           names=decomposition.ingredients)}
            # 검색 요청은 score_search_eval_100 기본값과 같다: 문구만, 제품 분류는 평가셋 값
            job = ReviewJob.model_validate({
                "schemaVersion": "1.0", "runId": f"hop-{case['case_id']}", "reviewId": "hop-compare",
                "stage": "AI_SCREENING", "title": "홉 비교", "productCategory": case.get("productCategory") or "GENERAL_FOOD",
                "channel": "DETAIL_PAGE", "mainIngredients": [], "text": text, "attachments": [], "recognitionNo": None})
            request = retrieval_request(job, as_of)
            t0 = time.perf_counter()
            response = service.search_evidence(request).model_dump(mode="json")
            base_seconds = time.perf_counter() - t0
            if response["status"] in ("FAILED",):
                raise RuntimeError(f"{case['case_id']}: search failed {response.get('failure')}")
            law = [(r["chunkId"], r["quote"]) for r in response["results"] if r["evidenceType"] == "LEGAL_PROVISION"]
            subs = sub_queries(decomposition) if args.query_mode == "decomposed" else []
            sub_hits = []
            if subs:
                t1 = time.perf_counter()
                lists = [[cid for cid, _ in law]]
                for part, query in subs:
                    with bundle.encoder_lock:
                        hits = bundle.retriever.search(query, k=args.sub_k, scope="law", as_of_date=args.as_of_date,
                                                       date_policy="IN_FORCE")
                    lists.append([h.chunk_id for h in hits])
                    sub_hits.append({"part": part, "query": query, "chunkIds": lists[-1]})
                quotes = dict(law)
                law = [(cid, quotes.get(cid) or (bundle.chunks.get(cid) or {}).get("text") or "")
                       for cid in merge_rankings(lists)]
                base_seconds += time.perf_counter() - t1

            def rank(candidates: set[str]) -> list[str]:
                with bundle.encoder_lock:
                    hits = bundle.retriever.search(text, k=len(candidates), scope="law", as_of_date=args.as_of_date,
                                                   date_policy="IN_FORCE", allowed_chunk_ids=candidates)
                return [h.chunk_id for h in hits]

            expansion = expand_hops([cid for cid, _ in law], run, rank, ref_cap=args.ref_cap,
                                    sibling_cap=args.sibling_cap)
            row = {"caseId": case["case_id"], "code": case.get("violation_type_code"), "query": text,
                   "status": response["status"], "decomposition": decomposition.to_dict(),
                   "queryMode": args.query_mode, "subQueries": sub_hits,
                   "ingredientClaims": claims,
                   "goldChunkIds": sorted({c for u in evidence_units(case) for c in u["relevant"]}),
                   "referenceChunkIds": (case.get("answer") or {}).get("reference_chunk_ids") or []}
            for hop in HOPS:
                extra = expansion.ids_through(hop)
                ranking = law + [(cid, (bundle.chunks.get(cid) or {}).get("text") or "") for cid in extra]
                row[f"hop{hop}"] = {
                    "seconds": round(base_seconds + expansion.ms_through(hop) / 1000, 3),
                    "added": len(extra), "candidates": expansion.candidates.get(hop, 0) if hop > 2 else 0,
                    "responseSize": len(ranking), "chunkIds": [cid for cid, _ in ranking],
                    "score": score_ranking(case, ranking), "recallAll": recall_all(case, ranking),
                    "referenceFound": reference_found(case, ranking),
                    "via": [vars(a) for h in HOPS if h <= hop for a in expansion.added[h]]}
            rows.append(row)
            print(f"{count}/{len(cases)} {case['case_id']} recallAll 2/3/5 = "
                  f"{row['hop2']['recallAll']}/{row['hop3']['recallAll']}/{row['hop5']['recallAll']} "
                  f"added 3/5 = {row['hop3']['added']}/{row['hop5']['added']}", flush=True)
    finally:
        driver.close()
        if service.graph is not None:
            service.graph.close()

    summary = summarize(rows)
    config = {"evalSet": args.eval_path.name, "evalSha256": file_sha256(args.eval_path),
              "indexVersion": service._default_version, "legalStrategy": args.legal_strategy,
              "asOfDate": args.as_of_date, "graphDatabase": args.graph_database, "refCap": args.ref_cap,
              "siblingCap": args.sibling_cap, "initSeconds": init_seconds,
              "queryMode": args.query_mode, "subK": args.sub_k if args.query_mode == "decomposed" else None,
              "llmBodyGate": os.environ.get("SEARCH_LLM_BODY_GATE", "off"), "caseCount": len(rows),
              "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "note": "홉 조항은 법령 결과 뒤에 붙어 상위 K 순위를 바꾸지 않는다. recallAll·referenceFound를 함께 본다."}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "case_rows.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                                  encoding="utf-8")
    (args.out_dir / "summary.json").write_text(json.dumps({"config": config, "summary": summary},
                                                          ensure_ascii=False, indent=2), encoding="utf-8")
    (args.out_dir / "tables.md").write_text(tables_markdown(rows, summary, config), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
