"""검색 평가셋 97건(search_candidates_100_approved)으로 재순위화 전후 검색 지표를 같은 K에서 잰다.

비교 두 가지 (같은 질의·같은 색인·같은 기준일):
  before - 하이브리드 결합만: BM25 + 벡터 검색을 순위 점수(RRF)로 합친 후보 상위 K (전체 문서 범위).
           판정 조항 우선, 질의 확장, 제품 적용 여부 정렬, 그래프 짝 조항, 인정번호 조회를 하지 않는다.
  after  - 운영 검색 응답: search_evidence()가 돌려준 results 순서
           (법령 topK 5 → 그래프 짝 조항 → 참고 사례 topK 3 [→ 인정번호가 있으면 제품 사실 topK 5]).
           review_worker --search live와 같은 초기화(start_service)를 쓴다.

지표 (strict = 정답 chunk ID, lenient = strict + 허용 chunk ID + 청크 본문에 정답 인용문 포함):
  Hit@K        상위 K에 필수 근거가 하나라도 있으면 1
  Recall@K     사례별 필수 근거 중 상위 K에서 찾은 비율의 평균
  Precision@K  상위 K 결과 중 관련 근거인 결과 수 / K (결과가 K보다 적어도 K로 나눈다)
  MRR          처음 나온 관련 근거 순위의 역수 평균 (응답 전체 기준, 없으면 0)
  필수 근거 확보율  필수 근거를 모두 응답 안(상위 10)에서 찾은 사례 비율
대상별 순위: 질의 종류(TARGET_BY_QUERY_TYPE)에 맞는 목록 안에서도 같은 지표를 잰다 (beforeTarget/afterTarget).
중복 점검: after 응답 안의 같은 chunk ID, 같은 (문서, 조항 인용) 반복 수를 센다.

입력: 모든 사례에 query 문장을 보낸다 (57건은 광고 원문이 없다).
제품 분류: 평가셋 productCategory, 없으면 GENERAL_FOOD.
인정번호: 질의에 YYYY-N 형식 번호가 있으면 사용자가 입력한 인정번호로 보고 요청에 넣는다 (운영 화면의 인정번호 칸과 같다).
          이때 제품 분류는 HEALTH_FUNCTIONAL_FOOD로 보낸다.

  uv run python -m scripts.score_search_eval_100 --index-version <색인> --as-of-date 2026-12-15 \
      --out-dir data/data_evaluation/search_baseline/eval100_<실행이름> [--limit 3]
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import re
import time

from scripts.capture_initial_search import capture, search_config, start_service
from scripts.eval_provenance import run_provenance
from scripts.run_retrieval_poc import load_cases
from src.retrieval.bm25_retriever import ROOT, file_sha256
from src.retrieval.product_fact_lookup import canonical_recognition_no
from src.retrieval.search_snapshot import write_jsonl
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.review_jobs import ReviewJob

EVAL_PATH = ROOT / "data" / "data_evaluation" / "search_candidates_100_approved.jsonl"
K_VALUES = (1, 3, 5, 10)
BEFORE_DEPTH = 10
# 인정번호 형식(YYYY-N). '인정번호' 낱말 없이 '2006-18 인정 제품'처럼 쓴 질의도 있다
_RECOGNITION = re.compile(r"(?<![\d-])((?:19|20)\d{2}-\d{1,3})(?![\d-])")
_SCOPES = {"LEGAL_PROVISION": "law", "REFERENCE_CASE": "reference"}  # search_evidence._SCOPES와 같다
# 질의 종류별로 정답이 나와야 할 응답 목록. 운영 응답은 법령 → 그래프 짝 조항 → 참고 사례 → 제품 사실 순으로 묶여 있어
# 사례 질의의 정답은 전체 순서에서 구조적으로 뒤에 온다. 그래서 같은 종류 목록 안의 순위도 함께 잰다 (정답 라벨은 쓰지 않음).
TARGET_BY_QUERY_TYPE = {
    "법령 조문": "LEGAL_PROVISION", "시행령·별표": "LEGAL_PROVISION", "고시·별표": "LEGAL_PROVISION",
    "해설서·사례집": "REFERENCE_CASE", "처분 사례": "REFERENCE_CASE", "처분·사례 원문": "REFERENCE_CASE",
    "제품 사실": "PRODUCT_FACT", "복수 근거 검색": None,
    "광고 문구": "LEGAL_PROVISION",  # 광고문구_검색골든셋: 광고 원문으로 법 제8조·별표1 근거를 찾는다
}


def _ns(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def evidence_units(case: dict) -> list[dict]:
    """필수 근거 단위. required_evidence_units가 없으면 requiredEvidence(v2 정규화)에서 만든다."""
    units = case.get("required_evidence_units")
    if units:
        return [{"id": u.get("evidence_id"), "relevant": set(u.get("relevant_chunk_ids") or []),
                 "allowed": set(u.get("allowed_answer_chunk_ids") or [])} for u in units]
    answer = case.get("answer") or {}
    allowed = set(answer.get("allowed_answer_chunk_ids") or [])
    out = []
    for item in case.get("requiredEvidence") or []:
        chunk = (item.get("sourceRef") or {}).get("chunkId")
        out.append({"id": item.get("id"), "relevant": {chunk} if chunk else set(), "allowed": allowed})
    if not out:
        out.append({"id": case["case_id"] + "-E01", "relevant": set(answer.get("relevant_chunk_ids") or []),
                    "allowed": allowed})
    return out


def score_ranking(case: dict, ranking: list[tuple[str, str]]) -> dict:
    """ranking: 순위대로 (chunk_id, 본문). 사례 하나의 strict·lenient 지표."""
    units = evidence_units(case)
    # 인용문은 사례 단위 필드라 단위가 하나일 때만 lenient 판정에 쓴다 (score_search_eval_40과 같다)
    citation = _ns((case.get("answer") or {}).get("citation")) if len(units) == 1 else ""
    if len(citation) < 8:  # '2023-40' 같은 짧은 값은 본문에 우연히 들어 있을 수 있어 인용문 일치로 보지 않는다
        citation = ""

    def unit_match(unit, cid, text, mode):
        if cid in unit["relevant"]:
            return True
        return mode == "lenient" and (cid in unit["allowed"] or bool(citation and citation in _ns(text)))

    out = {"resultCount": len(ranking), "unitIds": [u["id"] for u in units]}
    for mode in ("strict", "lenient"):
        first = []
        for unit in units:
            first.append(next((rank for rank, (cid, text) in enumerate(ranking, 1)
                               if unit_match(unit, cid, text, mode)), None))
        relevant_flags = [any(unit_match(u, cid, text, mode) for u in units) for cid, text in ranking]
        first_any = next((rank for rank, ok in enumerate(relevant_flags, 1) if ok), None)
        m = {"unitFirstRanks": first, "firstRelevantRank": first_any,
             "MRR": round(1 / first_any, 4) if first_any else 0.0,
             "allRequiredFound": int(all(r is not None and r <= 10 for r in first))}
        for k in K_VALUES:
            m[f"Hit@{k}"] = int(any(r is not None and r <= k for r in first))
            m[f"Recall@{k}"] = round(sum(r is not None and r <= k for r in first) / len(first), 4)
            m[f"Precision@{k}"] = round(sum(relevant_flags[:k]) / k, 4)
        out[mode] = m
    return out


def duplicate_check(results: list[dict]) -> dict:
    ids = Counter(r["chunkId"] for r in results)
    provisions = Counter((r.get("documentId"), r.get("citation")) for r in results if r.get("citation"))
    return {"duplicateChunkIds": sorted(c for c, n in ids.items() if n > 1),
            "repeatedProvisions": sorted(f"{d}|{c}" for (d, c), n in provisions.items() if n > 1)}


def summarize(rows: list[dict], key: str) -> dict:
    n = len(rows)
    out = {"n": n}
    for mode in ("strict", "lenient"):
        block = {}
        for metric in [*(f"{m}@{k}" for m in ("Hit", "Recall", "Precision") for k in K_VALUES), "MRR",
                       "allRequiredFound"]:
            total = sum(r[key][mode][metric] for r in rows)
            block[metric] = {"sum": round(total, 4), "n": n, "rate": round(total / n, 4) if n else None}
        out[mode] = block
    return out


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    parser.add_argument("--index-version", required=True)
    parser.add_argument("--as-of-date", required=True)
    parser.add_argument("--legal-strategy", default="guarded_v17_llm")
    parser.add_argument("--retriever", choices=("fused", "neo4j_fused"), default="fused")
    parser.add_argument("--vector-backend", choices=("numpy", "pgvector"), default="numpy")
    parser.add_argument("--no-graph", action="store_true")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="앞에서부터 이 수만 (시험 실행)")
    parser.add_argument("--use-product-facts", action="store_true",
                        help="서비스 입력처럼 평가셋 제품 정보를 검색 요청에 넘긴다: 질의에 인정번호가 없으면 "
                             "product_facts.recognition_no, 제품명 product_facts.name, 주원료 product_facts.ingredients, "
                             "제품 종류 product_category. 기본은 끔: 기존 결과와 같은 조건")
    args = parser.parse_args(argv)
    args.eval_path = args.eval_path.resolve()
    logging.basicConfig(level=logging.WARNING)
    as_of = date.fromisoformat(args.as_of_date)
    out_dir = args.out_dir
    if (out_dir / "scores.json").exists():
        raise FileExistsError(out_dir / "scores.json")

    # .env보다 먼저 정해 둔다 (load_dotenv는 이미 있는 값을 덮어쓰지 않는다)
    os.environ["DENSE_VECTOR_BACKEND"] = args.vector_backend
    os.environ["SEARCH_RETRIEVER"] = args.retriever
    cases = load_cases("all", args.eval_path)[: args.limit]
    service, trace, init_seconds = start_service(args.index_version, args.legal_strategy, not args.no_graph,
                                                 args.env_file)
    if service.retriever_name != args.retriever:
        from src.retrieval.search_evidence import initialize_search
        started = time.perf_counter()
        service = initialize_search(args.index_version, graph_expansion=not args.no_graph,
                                    legal_strategy=args.legal_strategy, retriever=args.retriever)
        init_seconds = round(time.perf_counter() - started, 1)
    config = search_config(service, legal_strategy=args.legal_strategy, requested_index=args.index_version,
                           init_seconds=init_seconds)
    bundle = service._bundle(service._default_version)

    records, rows = [], []
    for case in cases:
        text = case["query"]
        recognition = _RECOGNITION.search(text)
        recognition_no = recognition.group(1) if recognition else None
        if recognition_no is None and args.use_product_facts:
            recognition_no = canonical_recognition_no((case.get("product_facts") or {}).get("recognition_no"))
        facts = (case.get("product_facts") or {}) if args.use_product_facts else {}
        category = ("HEALTH_FUNCTIONAL_FOOD" if recognition_no
                    else case.get("productCategory")
                    or (case.get("product_category") if args.use_product_facts else None) or "GENERAL_FOOD")
        ingredients = [str(i) for i in facts.get("ingredients") or [] if str(i).strip()]
        job = ReviewJob.model_validate({
            "schemaVersion": "1.0", "runId": f"search100-{case['case_id']}", "reviewId": "search100",
            "stage": "AI_SCREENING", "title": facts.get("name") or "검색 평가셋 100건", "productCategory": category,
            "channel": "DETAIL_PAGE", "mainIngredients": ingredients, "text": text, "attachments": [],
            "recognitionNo": recognition_no})
        request = retrieval_request(job, as_of)

        started = time.perf_counter()
        with bundle.encoder_lock:
            raw = bundle.retriever.search(text, k=BEFORE_DEPTH, scope="all", as_of_date=args.as_of_date,
                                          date_policy="IN_FORCE")
        before_ms = round((time.perf_counter() - started) * 1000, 1)
        before_ranking = [(h.chunk_id, h.text) for h in raw]
        target = TARGET_BY_QUERY_TYPE.get(case.get("query_type"))
        if target in _SCOPES:
            with bundle.encoder_lock:
                scoped = bundle.retriever.search(text, k=BEFORE_DEPTH, scope=_SCOPES[target],
                                                 as_of_date=args.as_of_date, date_policy="IN_FORCE")
            before_target = [(h.chunk_id, h.text) for h in scoped]
        elif target == "PRODUCT_FACT":
            before_target = []  # 제품 사실 레코드는 검색 색인에 없고 인정번호 조회로만 찾는다
        else:
            before_target = before_ranking

        record = capture(service, trace, case["case_id"], request, smoke=bool(args.limit), repeat_check=False,
                         record_type="search_eval_100", extra={"queryType": case.get("query_type")})
        results = record["response"]["results"]
        after_ranking = [(r["chunkId"], r["quote"]) for r in results]
        after_target = ([(r["chunkId"], r["quote"]) for r in results if r["evidenceType"] == target]
                        if target else after_ranking)
        record["before"] = {"chunkIds": [c for c, _ in before_ranking], "elapsedMs": before_ms,
                            "targetChunkIds": [c for c, _ in before_target]}
        row = {"caseId": case["case_id"], "queryType": case.get("query_type"), "productCategory": category,
               "recognitionNo": recognition_no, "mainIngredients": ingredients, "target": target,
               "status": record["response"]["status"], "graph": record["trace"]["graph"]["status"],
               "beforeMs": before_ms, "afterMs": record["elapsedMs"],
               "before": score_ranking(case, before_ranking), "after": score_ranking(case, after_ranking),
               "beforeTarget": score_ranking(case, before_target), "afterTarget": score_ranking(case, after_target),
               "duplicates": duplicate_check(results),
               "goldChunkIds": sorted({c for u in evidence_units(case) for c in u["relevant"]}),
               "afterTop10": [c for c, _ in after_ranking[:10]], "beforeTop10": [c for c, _ in before_ranking]}
        record["score"] = {k: row[k] for k in ("before", "after", "beforeTarget", "afterTarget", "duplicates")}
        records.append(record)
        rows.append(row)
        print(case["case_id"], row["status"], "before=", row["before"]["strict"]["firstRelevantRank"],
              "after=", row["after"]["strict"]["firstRelevantRank"], f"{row['afterMs']}ms", flush=True)

    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "search_results.jsonl"
    rows_path = out_dir / "case_scores.jsonl"
    write_jsonl(results_path, records)
    write_jsonl(rows_path, rows)
    by_type = defaultdict(list)
    for row in rows:
        by_type[row["queryType"]].append(row)
    latency = {name: {"meanMs": round(sum(v) / len(v), 1), "p50Ms": _percentile(v, 0.5), "p95Ms": _percentile(v, 0.95)}
               for name, v in (("before", [r["beforeMs"] for r in rows]), ("after", [r["afterMs"] for r in rows]))}
    summary = {
        "artifact": "search_eval_100_rerank_comparison",
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "evalSet": {"path": str(args.eval_path.relative_to(ROOT)), "sha256": file_sha256(args.eval_path),
                    "caseCount": len(cases), "caseIds": [c["case_id"] for c in cases]},
        "request": {"asOfDate": args.as_of_date, "datePolicy": "IN_FORCE", "input": "query",
                    "productCategory": "평가셋 productCategory, 없으면 GENERAL_FOOD, 인정번호 질의는 HEALTH_FUNCTIONAL_FOOD",
                    "recognitionNo": ("질의의 인정번호, 없으면 product_facts.recognition_no" if args.use_product_facts
                                      else "질의의 인정번호만"),
                    "productFacts": ("제품명·주원료·product_category를 넘김" if args.use_product_facts
                                     else "넘기지 않음 (제품명 고정, 주원료 빈 목록)")},
        "search": {**config, "vectorBackend": args.vector_backend},
        "comparison": {"before": f"BM25+벡터 RRF 결합 상위 {BEFORE_DEPTH} (scope=all, IN_FORCE)",
                       "after": "search_evidence() 운영 응답 results 순서",
                       "beforeTarget": "질의 종류의 대상 범위(법령 law / 사례 reference)만 RRF 결합 상위 10. 제품 사실은 빈 목록",
                       "afterTarget": "운영 응답 중 질의 종류의 대상(evidenceType) 결과만 원래 순서로",
                       "targetByQueryType": TARGET_BY_QUERY_TYPE},
        "provenance": run_provenance(index_version=service._default_version, files={"eval": args.eval_path}),
        "outputs": {p.name: file_sha256(p) for p in (results_path, rows_path)},
        "summary": {
            "all": {"before": summarize(rows, "before"), "after": summarize(rows, "after")},
            "allByTarget": {"before": summarize(rows, "beforeTarget"), "after": summarize(rows, "afterTarget")},
            "byQueryType": {t: {"before": summarize(v, "before"), "after": summarize(v, "after"),
                                "beforeTarget": summarize(v, "beforeTarget"),
                                "afterTarget": summarize(v, "afterTarget")}
                            for t, v in sorted(by_type.items())},
            "searchStatus": dict(Counter(r["status"] for r in rows)),
            "graphStatus": dict(Counter(r["graph"] for r in rows)),
            "duplicates": {"casesWithDuplicateChunkIds": sum(bool(r["duplicates"]["duplicateChunkIds"]) for r in rows),
                           "casesWithRepeatedProvisions": sum(bool(r["duplicates"]["repeatedProvisions"]) for r in rows)},
            "latency": latency,
            "afterMissStrict": [r["caseId"] for r in rows if r["after"]["strict"]["firstRelevantRank"] is None],
        },
    }
    (out_dir / "scores.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    for block, side in (("all", "before"), ("all", "after"), ("allByTarget", "before"), ("allByTarget", "after")):
        a = summary["summary"][block][side]["strict"]
        print(block, end=" ")
        print(side, {m: a[m]["rate"] for m in ("Hit@1", "Hit@5", "Hit@10", "Recall@5", "Precision@5", "MRR",
                                               "allRequiredFound")})
    print(out_dir / "scores.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
