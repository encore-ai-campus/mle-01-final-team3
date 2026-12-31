"""Neo4j 장애 때 대체 검색과 복구가 실제로 동작하는지 확인한다 (GraphRAG 추론 엔진 산출물 2.1 장애 복구 검증).

가짜 객체 없이 실제 검색 서비스(neo4j_fused, pgvector 색인, 팀 Neo4j Aura)로 네 가지를 차례로 일으킨다.
팀 Neo4j는 끄거나 바꾸지 않는다. 장애는 이 프로세스 안의 접속 설정과 검색 쿼리 문장만 바꿔서 만든다.
조건 검색(filters)은 벡터 인덱스 이름을 쓰지 않으므로, 인덱스 이름을 바꿔서는 검색 중 장애가 나지 않는다.

  S1 시작 장애   접속 주소를 없는 주소로 두고 검색기를 시작한다 → 기존 dense(pgvector)로 시작해 검색이 계속되는지
  S2 연결 복구   주소를 되돌리고 쉬는 시간(60초)을 기다린다 → 다시 연결해 Neo4j 경로로 돌아오는지
  S3 검색 중 장애 연결된 상태에서 Neo4j로 보내는 검색 쿼리를 문법 오류 문장으로 바꾼다(Neo4j 서버가 실제 오류를 낸다)
                 → 그 요청은 대체 검색으로 답하고, 쉬는 동안 Neo4j를 부르지 않다가, 되돌리면 60초 뒤 복귀하는지
  S4 대체 끔      SEARCH_NEO4J_FALLBACK=off에서 시작 장애 → 예전처럼 검색기 준비가 실패하는지

각 단계에서 검색 응답 상태(FOUND 등), 근거 경로의 검색 방식(neo4j-vector-cypher / dense-fallback),
대체 횟수, 법령 근거 chunkId를 기록하고, 대체 결과가 같은 질의의 dense 검색과 같은지도 비교한다.
판정 모델과 OpenAI는 부르지 않는다(검색 전략 guarded_v17).

  uv run python -m scripts.verify_neo4j_fallback --index-version <색인> \
      --out data/data_evaluation/search_baseline/neo4j_fallback_<날짜>.json
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import logging
import os
from pathlib import Path
import time

from dotenv import load_dotenv

from src.retrieval.bm25_retriever import ROOT
from src.supervisor.retrieval_evidence import retrieval_request
from src.supervisor.review_jobs import ReviewJob

BAD_URI = "neo4j+ssc://neo4j-outage-test.invalid:7687"  # 없는 주소 (.invalid는 DNS에서 항상 실패한다)
BROKEN_QUERY = "RETURN outage_test("  # 문법 오류 Cypher
QUERY_CASES = ("AG-V2-0002", "AG-V2-0003", "AG-V2-0010")  # 신규 골든셋에서 Hit@5를 맞힌 문구 3건


class Collector(logging.Handler):
    """대체·복구 경고 로그를 결과 파일에 함께 남긴다."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {record.getMessage()}")


def load_queries(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
    by_id = {row.get("case_id"): row for row in rows}
    return [by_id[cid] for cid in QUERY_CASES]


def request_for(case: dict, as_of: date) -> dict:
    facts = case.get("product_facts") or {}
    job = ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": f"outage-{case['case_id']}", "reviewId": "outage-test",
        "stage": "AI_SCREENING", "title": facts.get("name") or "장애 복구 검증",
        "productCategory": case.get("product_category") or "GENERAL_FOOD", "channel": "DETAIL_PAGE",
        "mainIngredients": [str(i) for i in facts.get("ingredients") or []], "text": case["advertisement_copy"],
        "attachments": []})
    return retrieval_request(job, as_of)


def observe(service, semantic, cases, as_of, label) -> dict:
    """질의마다 검색 응답을 받아 상태·검색 방식·법령 근거를 기록한다."""
    rows = []
    for case in cases:
        before = semantic.fallback_count
        started = time.perf_counter()
        response = service.search_evidence(request_for(case, as_of))
        body = response.model_dump_json()
        rows.append({
            "caseId": case["case_id"], "status": response.status,
            "neo4jPath": "neo4j-vector-cypher" in body, "fallbackPath": "dense-fallback" in body,
            "fallbacksThisRequest": semantic.fallback_count - before,
            "legalChunkIds": [r.chunkId for r in response.results if r.evidenceType == "LEGAL_PROVISION"],
            "ms": round((time.perf_counter() - started) * 1000, 1)})
    print(f"[{label}]", [(r["caseId"], r["status"], "neo4j" if r["neo4jPath"] else "", "fallback" if r["fallbackPath"] else "")
                          for r in rows])
    return {"label": label, "connected": semantic.official is not None, "fallbackCount": semantic.fallback_count,
            "rows": rows}


def same_as_dense(semantic, cases, as_of) -> bool:
    """대체 중인 검색기의 결과가 같은 질의의 기존 dense 결과와 같은지 (법령 범위, 상위 10)."""
    kw = dict(k=10, scope="law", as_of_date=as_of.isoformat(), date_policy="IN_FORCE")
    return all([h.chunk_id for h in semantic.search(c["advertisement_copy"], **kw)]
               == [h.chunk_id for h in semantic.original.search(c["advertisement_copy"], **kw)] for c in cases)


def wait_cooldown(semantic, label):
    remaining = semantic._paused_until - semantic._clock()
    if remaining > 0:
        print(f"[{label}] 쉬는 시간 {remaining:.0f}초 기다립니다")
        time.sleep(remaining + 1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index-version", required=True)
    parser.add_argument("--as-of-date", default=date.today().isoformat())
    parser.add_argument("--queries", type=Path,
                        default=ROOT / "data" / "data_evaluation" / "광고문구_검색골든셋_v2.jsonl")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    load_dotenv(args.env_file)
    os.environ.update({"SEARCH_RETRIEVER": "neo4j_fused", "DENSE_VECTOR_BACKEND": "pgvector",
                       "SEARCH_NEO4J_FALLBACK": "on"})
    collector = Collector()
    logging.getLogger("src.retrieval").addHandler(collector)
    good_uri = os.environ["SEARCH_GRAPH_NEO4J_URI"]
    as_of, cases = date.fromisoformat(args.as_of_date), load_queries(args.queries)

    from src.retrieval.neo4j_cypher_retriever import FALLBACK_COOLDOWN_SECONDS, from_env
    from src.retrieval.search_evidence import EvidenceSearchService

    steps, checks = [], {}

    # S1 시작 장애: 없는 주소로 시작한다
    os.environ["SEARCH_GRAPH_NEO4J_URI"] = BAD_URI
    service = EvidenceSearchService(retriever="neo4j_fused", legal_strategy="guarded_v17").initialize(args.index_version)
    semantic = service._bundle(args.index_version).retriever.dense
    steps.append(observe(service, semantic, cases, as_of, "S1 시작 장애"))
    checks["S1_startsOnDense"] = semantic.official is None and all(
        r["status"] == "FOUND" and r["fallbackPath"] and not r["neo4jPath"] for r in steps[-1]["rows"])
    checks["S1_fallbackEqualsDense"] = same_as_dense(semantic, cases, as_of)

    # S2 연결 복구: 주소를 되돌리고 쉬는 시간이 지나면 다시 연결한다
    os.environ["SEARCH_GRAPH_NEO4J_URI"] = good_uri
    wait_cooldown(semantic, "S2")
    steps.append(observe(service, semantic, cases, as_of, "S2 연결 복구"))
    checks["S2_reconnected"] = semantic.official is not None and all(
        r["status"] == "FOUND" and r["neo4jPath"] and not r["fallbackPath"] for r in steps[-1]["rows"])

    # S3 검색 중 장애: Neo4j 서버가 실제로 오류를 내도록 없는 인덱스를 부르게 한다
    official = semantic.official
    real_query = official.retrieval_query
    official.retrieval_query = BROKEN_QUERY
    steps.append(observe(service, semantic, cases[:1], as_of, "S3 검색 중 장애"))
    first = steps[-1]["rows"][0]
    checks["S3_failedRequestAnsweredByFallback"] = (first["status"] == "FOUND" and first["fallbackPath"]
                                                    and first["fallbacksThisRequest"] > 0)
    calls = {"n": 0}
    original_search = official.get_search_results

    def counted(*a, **kw):
        calls["n"] += 1
        return original_search(*a, **kw)

    official.get_search_results = counted
    steps.append(observe(service, semantic, cases[1:], as_of, "S3 쉬는 중"))
    checks["S3_noNeo4jCallsWhilePaused"] = calls["n"] == 0 and all(
        r["status"] == "FOUND" and r["fallbackPath"] for r in steps[-1]["rows"])
    official.retrieval_query = real_query
    wait_cooldown(semantic, "S3")
    steps.append(observe(service, semantic, cases, as_of, "S3 복구"))
    checks["S3_recovered"] = calls["n"] > 0 and all(
        r["status"] == "FOUND" and r["neo4jPath"] and not r["fallbackPath"] for r in steps[-1]["rows"])
    official.get_search_results = original_search

    # S4 대체 끔: 시작 장애가 검색기 준비 실패로 나타난다
    os.environ.update({"SEARCH_GRAPH_NEO4J_URI": BAD_URI, "SEARCH_NEO4J_FALLBACK": "off"})
    try:
        from_env(semantic.original)
        checks["S4_failsWithoutFallback"] = False
        s4 = "예외 없음"
    except Exception as exc:  # noqa: BLE001 - 실패해야 정상이다
        checks["S4_failsWithoutFallback"] = True
        s4 = f"{type(exc).__name__}: {str(exc)[:160]}"
    print("[S4 대체 끔]", s4)
    os.environ.update({"SEARCH_GRAPH_NEO4J_URI": good_uri, "SEARCH_NEO4J_FALLBACK": "on"})

    result = {
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "indexVersion": args.index_version, "asOfDate": as_of.isoformat(), "retriever": "neo4j_fused",
        "vectorBackend": "pgvector", "legalStrategy": "guarded_v17", "cooldownSeconds": FALLBACK_COOLDOWN_SECONDS,
        "badUri": BAD_URI, "brokenQuery": BROKEN_QUERY, "queries": list(QUERY_CASES),
        "checks": checks, "passed": all(checks.values()), "steps": steps, "s4": s4, "warnings": collector.lines,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(checks, ensure_ascii=False, indent=2))
    print(args.out)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
