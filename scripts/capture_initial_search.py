"""운영 워커와 같은 검색 설정으로 표본별 최초 검색 응답을 저장한다 (A/B/C/D 공통 최초 근거, 채점하지 않음).

입력 JSONL 한 줄: {"id", "text", "productCategory", "recognitionNo"(없으면 null), "asOfDate"}.
model_gold_v1.jsonl처럼 이 필드를 가진 원장을 그대로 넣을 수 있다. 라벨 필드는 읽지 않는다.

  uv run python -m scripts.capture_initial_search --input <확정_판정_평가셋.jsonl> --split validation \
      --index-version <색인> --out-dir data/data_evaluation/cot_react/<실험버전>

출력: initial_search.jsonl(표본별 요청·응답 원문, src/retrieval/search_snapshot.py 형식)과 manifest.json.
--smoke를 주면 모든 기록과 manifest에 '스모크 테스트이며 공식 성능 점수가 아님'을 표시한다.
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

from scripts.eval_provenance import run_provenance
from src.model.build_finetune_data import make_job
from src.retrieval.annex_examples import examples_sha256
from src.retrieval.bm25_retriever import ROOT, file_sha256
from src.retrieval.dense_index import INDEX_ROOT
from src.retrieval.search_snapshot import SMOKE_NOTICE, sha256_json, snapshot_record, write_jsonl
from src.retrieval.search_evidence import (
    EXAMPLE_THRESHOLD, JUDGMENT_SLOTS, LEGAL_STRATEGIES, initialize_search, strategy_version,
)
from src.supervisor.retrieval_evidence import SEARCH_TARGETS, TOP_K, retrieval_request

SEARCH_LOGGER = "src.retrieval.search_evidence"


class SearchTrace(logging.Handler):
    """검색기가 남기는 로그에서 요청별 질의 확장·예약·그래프 결과를 모은다 (검색 동작은 건드리지 않는다)."""

    def __init__(self):
        super().__init__(logging.INFO)
        self.by_request: dict[str, dict] = {}

    def emit(self, record):
        request_id = getattr(record, "request_id", None)
        if request_id is None:
            return
        trace = self.by_request.setdefault(request_id, {"graph": {"status": "NOT_CALLED"}})
        message = record.getMessage()
        if message == "evidence search queries":
            # 검색기 로그는 12-22(#276)부터 질의 글 없이 규칙 이름(derived_query_rules)만 남긴다.
            # 읽는 쪽(q["rule"])이 그대로 돌도록 {"rule": …} 모양으로 맞춘다. 옛 로그면 그대로 쓴다.
            derived = getattr(record, "derived_queries", None)
            if derived is None:
                derived = [{"rule": rule} for rule in getattr(record, "derived_query_rules", None) or []]
            trace.setdefault("queries", {})[record.target] = {
                "strategy": record.search_strategy, "derivedQueries": derived,
                "reservedChunkIds": record.reserved_chunk_ids, "candidateCount": record.candidate_count,
                "judgmentCandidates": record.judgment_candidates, "exampleHits": record.example_hits}
        elif message == "graph expansion":
            trace["graph"] = {"status": "USED", "name": record.graph, "added": record.added,
                              "links": record.links}
        elif message == "graph expansion failed":
            trace["graph"] = {"status": "FAILED"}


def start_service(index_version: str | None, legal_strategy: str, graph: bool, env_file: Path):
    """review_worker.main()과 같은 순서: .env를 읽고 fused·그래프 확장·법령 전략으로 검색기를 준비한다."""
    load_dotenv(env_file)
    if not graph:
        os.environ["SEARCH_GRAPH_EXPANSION"] = "off"
    trace = SearchTrace()
    logger = logging.getLogger(SEARCH_LOGGER)
    logger.addHandler(trace)
    logger.setLevel(logging.INFO)
    # INFO는 trace로만 모으고 콘솔에는 경고 이상만 낸다
    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    logger.addHandler(console)
    logger.propagate = False
    started = time.perf_counter()
    service = initialize_search(index_version, graph_expansion=True, legal_strategy=legal_strategy)
    return service, trace, round(time.perf_counter() - started, 1)


def search_config(service, *, legal_strategy: str, requested_index: str | None, init_seconds: float) -> dict:
    graph = service.graph
    return {
        "entrypoint": "src.retrieval.search_evidence.search_evidence (review_worker --search live와 같은 초기화)",
        "retriever": service.retriever_name, "legalStrategy": legal_strategy,
        "searchStrategyVersion": strategy_version(legal_strategy),
        "requestedIndexVersion": requested_index, "resolvedIndexVersion": service._default_version,
        "indexRoot": str(service.index_root), "useExamples": service.use_examples,
        "examplesSha256": examples_sha256(), "exampleThreshold": EXAMPLE_THRESHOLD, "judgmentSlots": JUDGMENT_SLOTS,
        "graphExpansion": None if graph is None else {
            "name": graph.name, "database": getattr(graph, "database", None),
            "note": "그래프 장애는 검색 실패가 아니라 짝 조항 생략으로 처리된다. 표본별 graph 상태를 확인할 것"},
        "searchTargets": SEARCH_TARGETS, "topK": TOP_K, "productFactTopK": 5, "datePolicy": "IN_FORCE",
        "initSeconds": init_seconds,
    }


def capture(service, trace, sample_id: str, request: dict, *, smoke: bool, repeat_check: bool,
            record_type: str = "initial_search", extra: dict | None = None) -> dict:
    started = time.perf_counter()
    response = service.search_evidence(request)
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    payload = response.model_dump(mode="json")
    record_trace = trace.by_request.get(request["requestId"], {"graph": {"status": "NOT_CALLED"}})
    graph = service.graph
    if graph is not None and getattr(graph, "_clock", time.monotonic)() < getattr(graph, "_paused_until", 0.0):
        # Neo4j 장애로 짝 조항을 건너뛴 상태 (검색기는 실패로 보고하지 않는다)
        record_trace["graph"] = {**record_trace["graph"], "status": "UNAVAILABLE_SKIPPED"}
    deterministic = None
    if repeat_check:
        deterministic = sha256_json(service.search_evidence(request).model_dump(mode="json")) == sha256_json(payload)
    return snapshot_record(sample_id, request, payload, record_type=record_type, smoke_test=smoke, extra={
        "elapsedMs": elapsed, "repeatIdentical": deterministic, "trace": record_trace, **(extra or {})})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--split", action="append", help="이 구간만 (여러 번 지정 가능). 없으면 전체")
    parser.add_argument("--ids", help="쉼표로 구분한 표본 ID만")
    parser.add_argument("--index-version", help="권장: 명시. 없으면 검색기가 고른 최신 완성 색인을 기록한다")
    parser.add_argument("--legal-strategy", choices=LEGAL_STRATEGIES, default="guarded_v8",
                        help="guarded_v9: v8 + 공전 선택 조정, guarded_v10: v9 + 4·7호 가설 질의, guarded_v11: v10 + 그래프 조항 인용 확장, guarded_v12: v11 + 공전 영양성분 예외·시험법 후순위, guarded_v13: v12 + 영양성분 광고 4호 수치 가설 끔·예외 가설 켬 (실험용). CoT 기준선은 guarded_v8")
    parser.add_argument("--no-graph", action="store_true", help="그래프 확장 끄기 (운영 기본은 켬)")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true", help=SMOKE_NOTICE)
    parser.add_argument("--repeat-check", action="store_true", help="같은 요청을 두 번 보내 응답이 같은지 기록")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    with args.input.open(encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    rows = [r for r in rows if "id" in r and "text" in r]
    if args.split:
        rows = [r for r in rows if r.get("split") in args.split]
    if args.ids:
        wanted = args.ids.split(",")
        rows = [r for r in rows if r["id"] in wanted]
    if not rows or len({r["id"] for r in rows}) != len(rows):
        parser.error("선택한 표본이 없거나 ID가 중복됩니다")

    service, trace, init_seconds = start_service(args.index_version, args.legal_strategy, not args.no_graph,
                                                 args.env_file)
    config = search_config(service, legal_strategy=args.legal_strategy, requested_index=args.index_version,
                           init_seconds=init_seconds)
    records = []
    for row in rows:
        request = retrieval_request(make_job(row), date.fromisoformat(row["asOfDate"]))
        records.append(capture(service, trace, row["id"], request, smoke=args.smoke, repeat_check=args.repeat_check,
                               extra={"split": row.get("split")}))
        r = records[-1]["response"]
        print(row["id"], r["status"], {t: (s["status"], s["count"]) for t, s in r["targetStatuses"].items()},
              "graph=" + records[-1]["trace"]["graph"]["status"], flush=True)
    out = args.out_dir / "initial_search.jsonl"
    write_jsonl(out, records)
    manifest = {
        "artifact": "cot_react_initial_search", "smokeTest": args.smoke, **({"notice": SMOKE_NOTICE} if args.smoke else {}),
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {"path": str(args.input), "sha256": file_sha256(args.input), "splits": args.split,
                  "sampleIds": [r["id"] for r in rows]},
        "search": config,
        "provenance": run_provenance(index_version=service._default_version, files={"input": args.input}),
        "output": {"initial_search.jsonl": file_sha256(out)},
        "reuse": "A/B/C/D는 src.retrieval.search_snapshot.ReplaySearch(read_jsonl(initial_search.jsonl))를 "
                 "evaluate_with_search(job, search, judge, as_of=표본 asOfDate)의 search로 넘겨 같은 응답을 쓴다",
    }
    (args.out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out)
    return 0 if all(r["response"]["status"] not in ("FAILED", "PARTIAL") for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
