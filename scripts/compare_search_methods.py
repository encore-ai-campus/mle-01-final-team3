"""검색 방식 8가지를 같은 색인·평가셋·채점으로 비교한다 (운영 검색 코드와 기본값은 바꾸지 않는다).

  A  BM25만                         B  Dense만                 C  하이브리드 (A와 B를 RRF로 합침)
  C2 C 상위 30개 + 모델 기반 재순위화    D  규칙·LLM 결합 검색(guarded_v17_llm, 그래프 끔)
  E  D + 2홉 (그래프 켬, 운영 기본)     E2 E + 모델 기반 재순위화     F  E + 3홉 (최대 2회차)

순서 (단계마다 문항 하나가 끝날 때 저장하고, 같은 명령을 다시 실행하면 남은 문항부터 이어서 돈다):
  uv run python -m scripts.compare_search_methods search --set ad78 --rep 1 --out-dir <결과 폴더>   # 세트·회차마다 새 프로세스
  uv run python -m scripts.compare_search_methods rerank --out-dir <결과 폴더>                       # C2, E2
  uv run python -m scripts.compare_search_methods score --out-dir <결과 폴더>                        # 채점·검증·요약
  uv run python -m scripts.compare_search_methods judgment --out-dir <결과 폴더>                     # 부록: A~C를 판정 조항 안에서만
  uv run python -m scripts.compare_search_methods ablation --set ad78 --out-dir <결과 폴더>          # 부록: 운영 검색에서 BM25나 벡터를 뺌

지키는 것
- LLM 답은 repeat_20261224에 저장된 회차별 답의 복사본만 쓴다. OpenAI는 막아 두고, 저장된 답이 없으면 바로 멈춘다.
- 채점은 score_search_eval_100.score_ranking()을 쓴다. 순위는 법령 결과(LEGAL_PROVISION)만으로 매긴다.
- 시간은 검색마다 질의 임베딩 저장값을 비우고 잰다. D~F에는 LLM 호출 시간이 들어 있지 않다.
- 재순위 입력은 (광고 원문, 조항 본문), 후보 30개, max_length 512로 고정이다. 점수가 같으면 원래 순서를 지킨다.
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "data_evaluation"
REPEAT_DIR = DATA / "search_baseline" / "repeat_20261224"
INDEX_VERSION = ("dense-kure-v1-8b418a58-e967a98b9b17-ctx-v2-annex-heading-noparent-body-72a31c9ddb27"
                 "-cfg-903c9969b549")
AS_OF = "2026-12-22"
STRATEGY = "guarded_v17_llm"
SETS = {"ad78": DATA / "search_eval_ad_78_v4.jsonl", "new51": DATA / "search_eval_new_51_v3.jsonl"}
OLD_LABELS = {"new51": DATA / "search_eval_new_51.jsonl"}  # 측정 당시 정답 (부록)
EXPECTED_COUNT = {"ad78": 78, "new51": 51}
REPS = (1, 2, 3)
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"
RERANK_CANDIDATES = 30
RERANK_MAX_LENGTH = 512
RERANK_BATCH = 8
HOP_ROUNDS = 2
CONDITIONS = ("A", "B", "C", "C2", "D", "E", "E2", "F")
ONCE = ("A", "B", "C", "C2")  # LLM을 쓰지 않아 한 번만 잰다
COMPARISONS = (("A", "C"), ("B", "C"), ("C", "C2"), ("C", "D"), ("C2", "D"), ("D", "E"), ("E", "E2"), ("E", "F"))
METRICS = ("Hit@1", "Hit@3", "Hit@5", "Hit@10", "MRR", "Recall@5", "Recall@10", "allRequiredFound",
           "RecallAll", "allRequiredFoundAll")
BOOTSTRAP_N, BOOTSTRAP_SEED = 10_000, 20261229
# .env보다 먼저 정한다 (load_dotenv는 이미 있는 값을 덮어쓰지 않는다). 모두 2026-12-29 운영 기본값과 같다.
OPTIONS = {
    "DENSE_VECTOR_BACKEND": "pgvector", "SEARCH_RETRIEVER": "neo4j_fused", "SEARCH_LEGAL_STRATEGY": STRATEGY,
    "SEARCH_RULE_MISREAD_FIX": "on", "SEARCH_INGREDIENT_FUNCTIONAL": "on",
    "SEARCH_PAIR_NEXT_TO_ORIGIN": "off", "SEARCH_SINGLE_INGREDIENT": "off", "SEARCH_MEDICINE_INCLUSION": "off",
    "SEARCH_EVIDENCE_NOTES": "off", "SEARCH_FUNCTIONAL_FIRST": "off",
    "SEARCH_NOISE_FILTER": "category,organic", "SEARCH_NEO4J_FALLBACK": "on", "SEARCH_GRAPH_EXPANSION": "on",
    "SEARCH_LLM_FALLBACK": "v3", "SEARCH_LLM_MODEL": "gpt-6-luna", "SEARCH_LLM_BODY_GATE": "off",
    "SEARCH_ATTACH_FIGURES": "0", "SEARCH_ATTACH_CONTINUATION": "0", "INDEX_EXCLUDE_DOCUMENTS": "1",
    "EXCLUDE_LAW_HEADINGS": "0", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
}


# ---------------------------------------------------------------- 순수 계산
def rrf_ids(rankings: Sequence[Sequence[str]], rrf_k: int = 60) -> list[str]:
    """검증용 RRF. 운영 rrf_fuse()를 부르지 않고 따로 계산한다. 동점은 chunk ID 순."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, 1):
            scores[cid] = scores.get(cid, 0.0) + 1 / (rrf_k + rank)
    return sorted(scores, key=lambda cid: (-scores[cid], cid))


def rerank_order(ids: Sequence[str], scores: Mapping[str, float]) -> list[str]:
    """점수 내림차순. 점수가 같으면 원래 순서를 지킨다 (sorted는 안정 정렬)."""
    return sorted(ids, key=lambda cid: -scores[cid])


def full_metrics(score: Mapping) -> dict:
    """score_ranking()의 strict·lenient 한쪽 결과에 응답 전체 기준 지표를 더한다."""
    ranks = score["unitFirstRanks"]
    return {**{m: score[m] for m in METRICS if m in score},
            "RecallAll": round(sum(r is not None for r in ranks) / len(ranks), 4),
            "allRequiredFoundAll": int(all(r is not None for r in ranks)),
            "firstRelevantRank": score["firstRelevantRank"], "unitFirstRanks": ranks}


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def percentile(values: Sequence[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def latency(rep_values: Sequence[Sequence[float]]) -> dict:
    """회차별 평균·p50·p95를 구한 뒤 회차 평균을 낸다 (ms)."""
    return {"meanMs": round(mean([mean(v) for v in rep_values]), 1),
            "p50Ms": round(mean([percentile(v, .5) for v in rep_values]), 1),
            "p95Ms": round(mean([percentile(v, .95) for v in rep_values]), 1),
            "perRepMeanMs": [round(mean(v), 1) for v in rep_values]}


def paired_bootstrap(diffs: Sequence[float], n: int = BOOTSTRAP_N, seed: int = BOOTSTRAP_SEED) -> dict:
    """문항별 차이(회차 평균 뒤)를 문항 단위로 다시 뽑아 평균 차이의 95% 구간을 구한다."""
    import numpy as np
    values = np.asarray(diffs, dtype=float)
    picks = np.random.default_rng(seed).integers(0, len(values), size=(n, len(values)))
    low, high = np.percentile(values[picks].mean(axis=1), [2.5, 97.5])
    return {"diff": round(float(values.mean()), 4), "low": round(float(low), 4), "high": round(float(high), 4)}


def changed_cases(before: Mapping[str, float], after: Mapping[str, float]) -> dict:
    """문항별 회차 평균을 비교한다. 일부 회차에서만 달라진 문항도 센다."""
    better = [cid for cid in before if after[cid] > before[cid] + 1e-9]
    worse = [cid for cid in before if after[cid] < before[cid] - 1e-9]
    return {"better": len(better), "worse": len(worse), "betterIds": better, "worseIds": worse}


def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def append_row(path: Path, row: Mapping) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


# ---------------------------------------------------------------- 실행 조건 기록
def machine_info() -> dict:
    try:
        cpu = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        cpu = platform.processor()
    return {"cpu": cpu, "logicalCores": os.cpu_count(), "platform": platform.platform(),
            "python": platform.python_version()}


def git_state() -> dict:
    def run(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                              check=True).stdout.strip()
    changed = run("-c", "core.quotepath=false", "status", "--porcelain", "--", "src", "scripts")
    return {"commit": run("rev-parse", "HEAD"), "dirty": bool(changed), "changedFiles": changed.splitlines()}


def write_info(path: Path, info: dict) -> None:
    """실행할 때마다 한 줄씩 남긴다 (이어서 돌린 기록도 남는다)."""
    append_row(path, {"startedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"), **info})


# ---------------------------------------------------------------- 검색 (A~F)
class BlockedOpenAI:
    """OpenAI 호출을 막고 횟수를 센다. 검색기가 예외를 삼키므로 문항마다 calls를 확인한다."""
    calls = 0

    def _refuse(self):
        type(self).calls += 1
        raise RuntimeError("저장된 LLM 답이 없습니다 (이 측정은 OpenAI를 부르지 않습니다)")

    def with_options(self, **_):
        self._refuse()

    @property
    def chat(self):
        self._refuse()


class WarningLog(logging.Handler):
    """경고 문장만 모은다 (접속 주소가 든 extra는 읽지 않는다)."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(f"{record.name}: {record.getMessage().splitlines()[0][:200]}")


def build_request(case: dict) -> dict:
    """score_search_eval_100 --use-product-facts와 같은 요청."""
    from scripts.score_search_eval_100 import _RECOGNITION
    from src.retrieval.product_fact_lookup import canonical_recognition_no
    from src.supervisor.retrieval_evidence import retrieval_request
    from src.supervisor.review_jobs import ReviewJob
    text, facts = case["query"], case.get("product_facts") or {}
    found = _RECOGNITION.search(text)
    recognition_no = found.group(1) if found else canonical_recognition_no(facts.get("recognition_no"))
    category = ("HEALTH_FUNCTIONAL_FOOD" if recognition_no
                else case.get("productCategory") or case.get("product_category") or "GENERAL_FOOD")
    job = ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": f"search100-{case['case_id']}", "reviewId": "search100",
        "stage": "AI_SCREENING", "title": facts.get("name") or "검색 평가셋 100건", "productCategory": category,
        "channel": "DETAIL_PAGE", "mainIngredients": [str(i) for i in facts.get("ingredients") or [] if str(i).strip()],
        "text": text, "attachments": [], "recognitionNo": recognition_no})
    return retrieval_request(job, date.fromisoformat(AS_OF))


def extend_hops(service, request: dict, payload: dict) -> tuple[dict, int]:
    """review_retry와 같은 규칙으로 3홉을 최대 HOP_ROUNDS회 붙인다. (응답, 실제 회차 수)."""
    from src.supervisor.review_plan import LLM_STRATEGY
    from src.supervisor.review_retry import HOP_METHOD, RetryPolicy, hop_frontier, make_hop_augmenter, next_method
    augment, expanded, rounds = make_hop_augmenter(service.hop_items), [], 0
    policy = RetryPolicy(limit=HOP_ROUNDS)
    while rounds < policy.limit and next_method(
            {"strategy": LLM_STRATEGY}, [LLM_STRATEGY], 1, payload=payload, policy=policy, hop_available=True,
            expanded=expanded) == HOP_METHOD:
        origins = hop_frontier(payload, expanded)
        payload = augment(SimpleNamespace(run_id=request["runId"]), request, payload, origins)
        expanded, rounds = [*expanded, *origins], rounds + 1
    return payload, rounds


def prepare_llm_cache(set_name: str, rep: int, work_dir: Path) -> tuple[Path, Path]:
    source = REPEAT_DIR / f"{set_name}_on_r{rep}" / "llm_answers.jsonl"
    copy = work_dir / f"{set_name}_r{rep}" / "llm_answers.jsonl"
    copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, copy)
    return source, copy


def run_search(args) -> int:
    source_cache, cache = prepare_llm_cache(args.set, args.rep, ROOT / "tmp" / "method_compare_llm")
    os.environ.update(OPTIONS)
    os.environ["SEARCH_LLM_CACHE"] = str(cache)
    os.environ["OPENAI_API_KEY"] = "blocked-in-this-measurement"
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")

    from scripts.capture_initial_search import SEARCH_LOGGER, SearchTrace, search_config
    from scripts.run_retrieval_poc import load_cases
    from src.retrieval.bm25_retriever import file_sha256
    from src.retrieval.fusion import FUSION_DEPTH
    from src.retrieval.search_evidence import initialize_search

    out = args.out_dir / f"search_{args.set}_r{args.rep}.jsonl"
    cases = load_cases("all", SETS[args.set])[: args.limit]
    done = {r["caseId"] for r in read_rows(out)}
    todo = [c for c in cases if c["case_id"] not in done]
    if not todo:
        print(f"{out.name}: 이미 {len(done)}건 완료")
        return 0

    warnings = WarningLog()
    logging.getLogger().addHandler(warnings)
    trace = SearchTrace()
    logging.getLogger(SEARCH_LOGGER).addHandler(trace)
    logging.getLogger(SEARCH_LOGGER).setLevel(logging.INFO)

    started = time.perf_counter()
    service = initialize_search(INDEX_VERSION, graph_expansion=True, legal_strategy=STRATEGY, retriever="neo4j_fused")
    init_seconds = round(time.perf_counter() - started, 1)
    graph = service.graph
    if graph is None:
        raise SystemExit("그래프 접속 정보가 없어 E와 F를 잴 수 없습니다")
    bundle = service._bundle(service._default_version)
    vector = bundle.retriever.dense
    llm = service._llm_hypothesizer()
    llm._client = BlockedOpenAI()
    if Path(llm.cache_path) != cache:
        raise SystemExit("LLM 답 저장 파일이 회차별 복사본이 아닙니다")
    cache_sha = file_sha256(cache)
    write_info(args.out_dir / "run_info.jsonl", {
        "stage": "search", "set": args.set, "rep": args.rep, "limit": args.limit, "git": git_state(),
        "machine": machine_info(), "evalSha256": file_sha256(SETS[args.set]), "asOfDate": AS_OF,
        "datePolicy": "IN_FORCE", "options": OPTIONS, "useProductFacts": True,
        "vectorSearch": "A~F의 벡터 검색은 Neo4j 벡터 색인(VectorCypherRetriever). pgvector는 색인 정보와 장애 대체용",
        "llmAnswers": {"source": source_cache.relative_to(ROOT).as_posix(), "sha256": cache_sha},
        "search": search_config(service, legal_strategy=STRATEGY, requested_index=INDEX_VERSION,
                                init_seconds=init_seconds)})

    dates = dict(scope="law", as_of_date=AS_OF, date_policy="IN_FORCE")

    def timed(call):
        bundle.dense.embedder._saved_query.cache_clear()  # 앞 조건이 계산한 질의 임베딩을 다시 쓰지 않게 한다
        begin = time.perf_counter()
        value = call()
        return value, round((time.perf_counter() - begin) * 1000, 1)

    def use_graph(on: bool):
        # 검색기는 그래프를 이 두 값으로만 본다. 새로 만든 graph_expansion=False 서비스와 같은 상태가 된다
        service.graph, vector.expand_graph = (graph if on else None), on

    def raw(retriever, text, k):
        with bundle.encoder_lock:
            return [h.chunk_id for h in retriever.search(text, k=k, **dates)]

    def evidence(request):
        trace.by_request.pop(request["requestId"], None)
        response, ms = timed(lambda: service.search_evidence(request))
        payload = response.model_dump(mode="json")
        return payload, ms, trace.by_request.pop(request["requestId"], {})

    def compact(payload):
        results = payload["results"]
        return {"status": payload["status"],
                "legal": [r["chunkId"] for r in results if r["evidenceType"] == "LEGAL_PROVISION"],
                "response": [r["chunkId"] for r in results]}

    def measure(case, index):
        text, request = case["query"], build_request(case)
        steps, row = {}, {}

        def base(name, retriever, k):
            use_graph(False)
            ids, ms = timed(lambda: raw(retriever, text, k))
            row[name] = {"ids": ids[:10], "ms": ms}
            if name == "C":
                row["C"]["top30"] = ids

        def step_d():
            use_graph(False)
            payload, ms, _ = evidence(request)
            row["D"] = {**compact(payload), "ms": ms}

        def step_e():
            use_graph(True)
            payload, ms, seen = evidence(request)
            queries = (seen.get("queries") or {}).get("LEGAL_PROVISION") or {}
            row["E"] = {**compact(payload), "ms": ms, "graph": (seen.get("graph") or {}).get("status"),
                        "pairs": (seen.get("graph") or {}).get("added", []),
                        "rules": [q["rule"] for q in queries.get("derivedQueries", [])]}
            (extended, rounds), hop_ms = timed(lambda: extend_hops(service, request, payload))
            row["F"] = {**compact(extended), "ms": round(ms + hop_ms, 1), "hopMs": hop_ms, "rounds": rounds}

        if args.rep == 1:
            # C는 30개까지 받아 C2의 후보로도 쓴다. 검색기가 늘 FUSION_DEPTH만큼 찾아 합치므로 상위 10개와 시간은 같다
            steps = {"A": lambda: base("A", bundle.retriever.bm25, 10), "B": lambda: base("B", vector, 10),
                     "C": lambda: base("C", bundle.retriever, RERANK_CANDIDATES)}
        steps |= {"D": step_d, "E": step_e}
        # 먼저 잰 조건이 서버 쪽 저장값을 데워 뒤 조건이 빨라지지 않게 문항마다 순서를 뒤집는다
        for name in (list(steps) if index % 2 == 0 else list(reversed(steps))):
            steps[name]()
        if args.rep == 1:  # RRF 검증용 (시간에는 넣지 않는다)
            use_graph(False)
            row["fusionInputs"] = {"bm25": raw(bundle.retriever.bm25, text, FUSION_DEPTH),
                                   "dense": raw(vector, text, FUSION_DEPTH)}
        use_graph(True)
        return row

    index_of = {c["case_id"]: i for i, c in enumerate(cases)}
    measure(todo[0], 0)  # 준비 운동: 후보 목록 계산과 첫 연결 시간을 측정에서 뺀다
    for case in todo:
        for attempt in range(3):
            warnings.messages.clear()
            fallback_before = vector.fallback_count
            row = measure(case, index_of[case["case_id"]])
            if BlockedOpenAI.calls:
                raise SystemExit(f"{case['case_id']}: 저장된 LLM 답이 없어 멈춥니다")
            problems = list(warnings.messages)
            if vector.fallback_count != fallback_before:
                problems.append("dense-fallback")
            if row["E"]["graph"] != "USED":
                problems.append(f"graph={row['E']['graph']}")
            problems += [f"{k}={row[k]['status']}" for k in "DEF" if row[k]["status"] in ("FAILED", "PARTIAL")]
            if not problems:
                break
            append_row(args.out_dir / "retried.jsonl", {"set": args.set, "rep": args.rep, "caseId": case["case_id"],
                                                        "attempt": attempt + 1, "problems": problems})
            print("다시 잽니다", case["case_id"], problems, flush=True)
            time.sleep(65)  # 그래프·Neo4j 쉬는 시간(60초)이 지난 뒤 다시
        else:
            raise SystemExit(f"{case['case_id']}: 3번 재도 문제가 남아 멈춥니다 {problems}")
        append_row(out, {"caseId": case["case_id"], "attempts": attempt + 1, **row})
        print(case["case_id"], {k: v["ms"] for k, v in row.items() if "ms" in v}, flush=True)
    if file_sha256(cache) != cache_sha or llm.calls or llm.failures:
        raise SystemExit("LLM 답 저장 파일이 바뀌었거나 새 호출·실패가 있습니다")
    return 0


# ---------------------------------------------------------------- 모델 기반 재순위화 (C2, E2)
def load_texts(ids: set[str]) -> dict[str, str]:
    from src.data_chunking import chunk_store as CS
    texts = {c["chunk_id"]: c["text"] for c in CS.iter_chunks(source=CS.TEXT_PATH) if c["chunk_id"] in ids}
    # 운영 응답에는 제품·원료 레코드도 섞여 있다. 레코드는 문서별 파일에 따로 있다
    for doc in sorted({cid.split(":")[0] for cid in ids - set(texts)}):
        if (path := CS.RECORDS_DIR / f"{doc}.jsonl").exists():
            texts |= {c["chunk_id"]: c["text"] for c in CS.iter_chunks(source=path) if c["chunk_id"] in ids}
    if missing := ids - set(texts):
        raise SystemExit(f"본문을 찾지 못한 조항: {sorted(missing)[:5]}")
    return texts


def run_rerank(args) -> int:
    os.environ.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    from scripts.run_retrieval_poc import load_cases
    import sentence_transformers
    import torch
    from sentence_transformers import CrossEncoder

    out, score_path = args.out_dir / "rerank.jsonl", args.out_dir / "rerank_scores.jsonl"
    done = {(r["set"], r["kind"], r["rep"], r["caseId"]) for r in read_rows(out)}
    saved = {(r["set"], r["caseId"], r["chunkId"]): r["score"] for r in read_rows(score_path)}
    jobs, queries = [], {}
    for name in SETS:
        queries |= {(name, c["case_id"]): c["query"] for c in load_cases("all", SETS[name])}
        for row in read_rows(args.out_dir / f"search_{name}_r1.jsonl"):
            jobs.append((name, "C2", 1, row["caseId"], row["C"]["top30"]))
        for rep in REPS:
            for row in read_rows(args.out_dir / f"search_{name}_r{rep}.jsonl"):
                jobs.append((name, "E2", rep, row["caseId"], row["E"]["legal"]))
    texts = load_texts({cid for *_, ids in jobs for cid in ids})
    jobs = [j for j in jobs if j[:4] not in done]
    if not jobs:
        print("재순위화: 이미 완료")
        return 0
    started = time.perf_counter()
    model = CrossEncoder(RERANK_MODEL, max_length=RERANK_MAX_LENGTH, device="cpu", local_files_only=True)
    load_seconds = round(time.perf_counter() - started, 1)

    def predict(query, ids):
        # 원점수(로짓)를 쓴다. 시그모이드를 씌우면 값이 뭉쳐 동점이 생길 수 있다
        begin = time.perf_counter()
        values = model.predict([(query, texts[cid]) for cid in ids], batch_size=RERANK_BATCH,
                               activation_fn=torch.nn.Identity(), show_progress_bar=False)
        return {cid: float(v) for cid, v in zip(ids, values)}, round((time.perf_counter() - begin) * 1000, 1)

    def token_count(query, cid):
        return len(model.tokenizer(query, texts[cid], truncation=False)["input_ids"])

    write_info(args.out_dir / "run_info.jsonl", {
        "stage": "rerank", "git": git_state(), "machine": machine_info(), "model": RERANK_MODEL,
        "revision": getattr(model.model.config, "_commit_hash", None) or (
            Path.home() / ".cache/huggingface/hub/models--BAAI--bge-reranker-v2-m3/refs/main").read_text().strip(),
        "maxLength": model.max_seq_length, "candidates": RERANK_CANDIDATES, "batchSize": RERANK_BATCH,
        "input": "(광고 원문, 조항 본문)", "score": "logit", "threads": torch.get_num_threads(),
        "sentenceTransformers": sentence_transformers.__version__, "torch": torch.__version__,
        "loadSeconds": load_seconds})
    first = jobs[0]
    predict(queries[first[0], first[3]], first[4][:RERANK_BATCH])  # 준비 운동
    for name, kind, rep, case_id, ids in jobs:
        query = queries[name, case_id]
        known = {cid: saved[name, case_id, cid] for cid in ids if (name, case_id, cid) in saved}
        # 시간은 C2와 E2 1회차에서만 잰다. 이때는 저장된 점수가 있어도 모두 새로 계산한다
        timed = rep == 1
        targets = ids if timed else [cid for cid in ids if cid not in known]
        fresh, ms = predict(query, targets) if targets else ({}, 0.0)
        for cid in fresh:
            if cid not in known:
                saved[name, case_id, cid] = known[cid] = fresh[cid]
                append_row(score_path, {"set": name, "caseId": case_id, "chunkId": cid, "score": fresh[cid],
                                        "tokens": token_count(query, cid)})
        drift = max((abs(fresh[cid] - known[cid]) for cid in fresh), default=0.0)
        order = rerank_order(ids, known)
        append_row(out, {"set": name, "kind": kind, "rep": rep, "caseId": case_id, "input": ids,
                         "ids": order[:10] if kind == "C2" else order, "ms": ms if timed else None,
                         "pairs": len(ids), "maxScoreDrift": round(drift, 6)})
        if timed:
            print(name, kind, case_id, len(ids), f"{ms}ms", flush=True)
    return 0


# ---------------------------------------------------------------- 채점과 검증
def summarize_set(per_case: Mapping[str, Mapping[str, list[dict]]], mode: str) -> dict:
    """per_case[조건][문항] = 회차별 지표 목록 → 조건별 평균·합계·회차 범위."""
    out = {}
    for name, cases in per_case.items():
        reps = len(next(iter(cases.values())))
        block = {"n": len(cases), "reps": reps}
        for metric in METRICS:
            sums = [sum(rows[i][mode][metric] for rows in cases.values()) for i in range(reps)]
            block[metric] = {"rate": round(mean(sums) / len(cases), 4), "sum": round(mean(sums), 4),
                             "perRepSum": [round(s, 4) for s in sums]}
        out[name] = block
    return out


def run_score(args) -> int:
    from scripts.run_retrieval_poc import load_cases
    from scripts.score_search_eval_100 import evidence_units, score_ranking
    from src.retrieval.bm25_retriever import file_sha256

    checks, summary, case_rows = [], {}, []

    def check(name, ok, detail=None):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    rerank = {(r["set"], r["kind"], r["rep"], r["caseId"]): r for r in read_rows(args.out_dir / "rerank.jsonl")}
    for name, eval_path in SETS.items():
        cases = {c["case_id"]: c for c in load_cases("all", eval_path)}
        runs = {rep: {r["caseId"]: r for r in read_rows(args.out_dir / f"search_{name}_r{rep}.jsonl")} for rep in REPS}
        if args.limit:
            cases = dict(list(cases.items())[: args.limit])
        expected = args.limit or EXPECTED_COUNT[name]
        complete = (len(cases) == expected and all(set(runs[rep]) == set(cases) for rep in REPS)
                    and all((name, k, rep, cid) in rerank for cid in cases
                            for k, rep in [("C2", 1), *(("E2", rep) for rep in REPS)]))
        check(f"{name}: 모든 조건 {expected}건, 빠진 문항 0건", complete,
              {rep: len(runs[rep]) for rep in REPS})
        if not complete:
            continue
        first = runs[1]
        ids_of = {}  # 조건 → 문항 → 회차별 법령 순위
        for cid in cases:
            for cond in "ABC":
                ids_of.setdefault(cond, {})[cid] = [first[cid][cond]["ids"]]
            ids_of.setdefault("C2", {})[cid] = [rerank[name, "C2", 1, cid]["ids"]]
            for cond in "DEF":
                ids_of.setdefault(cond, {})[cid] = [runs[rep][cid][cond]["legal"] for rep in REPS]
            ids_of.setdefault("E2", {})[cid] = [rerank[name, "E2", rep, cid]["ids"] for rep in REPS]
        response_ids = {cid: [runs[rep][cid]["E"]["response"] for rep in REPS] for cid in cases}
        texts = load_texts({i for block in [*ids_of.values(), response_ids] for lists in block.values()
                            for ids in lists for i in ids} | {i for cid in cases for i in first[cid]["C"]["top30"]})

        def score(labels, cid, ids):
            scored = score_ranking(labels[cid], [(i, texts[i]) for i in ids])
            return {m: full_metrics(scored[m]) for m in ("strict", "lenient")}

        def score_all(labels):
            return {cond: {cid: [score(labels, cid, ids) for ids in lists] for cid, lists in ids_of[cond].items()}
                    for cond in CONDITIONS}

        per_case = score_all(cases)
        block = {"evalSet": eval_path.relative_to(ROOT).as_posix(), "evalSha256": file_sha256(eval_path),
                 "strict": summarize_set(per_case, "strict"), "lenient": summarize_set(per_case, "lenient")}

        # 시간
        rerank_ms = {k: {cid: rerank[name, k, 1, cid]["ms"] for cid in cases} for k in ("C2", "E2")}
        times = {**{c: [[first[cid][c]["ms"] for cid in cases]] for c in "ABC"},
                 "C2": [[first[cid]["C"]["ms"] + rerank_ms["C2"][cid] for cid in cases]],
                 **{c: [[runs[rep][cid][c]["ms"] for cid in cases] for rep in REPS] for c in "DEF"},
                 "E2": [[runs[rep][cid]["E"]["ms"] + rerank_ms["E2"][cid] for cid in cases] for rep in REPS]}
        block["latency"] = {c: latency(times[c]) for c in CONDITIONS}
        block["addedLatency"] = {"C2": latency([list(rerank_ms["C2"].values())]),
                                 "E2": latency([list(rerank_ms["E2"].values())]),
                                 "F": latency([[runs[rep][cid]["F"]["hopMs"] for cid in cases] for rep in REPS])}

        # 비교: 회차 평균을 낸 문항별 값으로
        def case_mean(cond, metric):
            return {cid: mean([r["strict"][metric] for r in rows]) for cid, rows in per_case[cond].items()}

        block["comparisons"] = {}
        for before, after in COMPARISONS:
            entry = {}
            for metric in ("Hit@5", "MRR", "allRequiredFound", "allRequiredFoundAll"):
                x, y = case_mean(before, metric), case_mean(after, metric)
                entry[metric] = {**changed_cases(x, y), "bootstrap95": paired_bootstrap([y[c] - x[c] for c in x])}
            block["comparisons"][f"{before}→{after}"] = entry

        # C 상위 30개 안 정답 비율 (C2의 한계)
        ceiling = {cid: score(cases, cid, first[cid]["C"]["top30"])["strict"] for cid in cases}
        block["C_top30"] = {"anyFound": sum(c["firstRelevantRank"] is not None for c in ceiling.values()),
                            "allFound": sum(c["allRequiredFoundAll"] for c in ceiling.values()),
                            "recall": round(mean([c["RecallAll"] for c in ceiling.values()]), 4), "n": len(cases)}

        # 운영 응답 전체 순서 채점과 12/24 기록 비교
        old_path = OLD_LABELS.get(name)
        old_cases = {c["case_id"]: c for c in load_cases("all", old_path)} if old_path else cases
        if old_path:
            same = all(old_cases[cid]["query"] == cases[cid]["query"]
                       and old_cases[cid].get("product_facts") == cases[cid].get("product_facts") for cid in cases)
            check(f"{name}: 측정 당시 평가셋과 문구·제품 정보가 같음", same)
            old_scores = score_all(old_cases)
            block["oldLabels"] = {"evalSet": old_path.relative_to(ROOT).as_posix(),
                                  "evalSha256": file_sha256(old_path), "strict": summarize_set(old_scores, "strict")}
        block["productionOrder"] = []
        for i, rep in enumerate(REPS):
            folder = REPEAT_DIR / f"{name}_on_r{rep}"
            recorded = {r["caseId"]: r for r in read_rows(folder / "case_scores.jsonl")}
            now_hits = {cid: score(old_cases, cid, response_ids[cid][i])["strict"]["Hit@5"] for cid in cases}
            new_hits = {cid: score(cases, cid, response_ids[cid][i])["strict"]["Hit@5"] for cid in cases}
            old_hits = {cid: recorded[cid]["after"]["strict"]["Hit@5"] for cid in cases}
            diff_hit = [cid for cid in cases if now_hits[cid] != old_hits[cid]]
            diff_top = [cid for cid in cases if response_ids[cid][i][:10] != recorded[cid]["afterTop10"]]
            block["productionOrder"].append({"rep": rep, "Hit@5": sum(new_hits.values()),
                                             "Hit@5_측정당시정답": sum(now_hits.values()),
                                             "recorded": sum(old_hits.values()), "differentHitIds": diff_hit,
                                             "differentTop10Ids": diff_top})
            check(f"{name} r{rep}: E 운영 응답 Hit@5가 12/24 기록과 같음", not diff_hit,
                  {"now": sum(now_hits.values()), "recorded": sum(old_hits.values()), "ids": diff_hit,
                   "top10Different": diff_top})

        # 구조 검증
        bad = [cid for cid in cases if rrf_ids(list(first[cid]["fusionInputs"].values()))[:RERANK_CANDIDATES]
               != first[cid]["C"]["top30"]]
        check(f"{name}: C = A와 B의 RRF", not bad, bad)
        bad = [cid for cid in cases if first[cid]["fusionInputs"]["bm25"][:10] != first[cid]["A"]["ids"]
               or first[cid]["fusionInputs"]["dense"][:10] != first[cid]["B"]["ids"]]
        check(f"{name}: A·B 상위 10개가 RRF 입력의 앞 10개와 같음", not bad, bad)
        bad = [cid for cid in cases if not set(ids_of["C2"][cid][0]) <= set(first[cid]["C"]["top30"])
               or rerank[name, "C2", 1, cid]["input"] != first[cid]["C"]["top30"]]
        check(f"{name}: C2가 C 상위 30개 안에 있음", not bad, bad)
        pairs = [(cid, i) for cid in cases for i in range(len(REPS))]
        bad = [p for p in pairs if sorted(ids_of["E2"][p[0]][p[1]]) != sorted(ids_of["E"][p[0]][p[1]])]
        check(f"{name}: E2는 E와 순서만 다름", not bad, bad)
        bad = [p for p in pairs if ids_of["F"][p[0]][p[1]][:len(ids_of["E"][p[0]][p[1]])] != ids_of["E"][p[0]][p[1]]]
        check(f"{name}: F의 앞부분이 E와 같음", not bad, bad)
        lost = [p[0] + f"/r{p[1] + 1}" for p in pairs if set(ids_of["D"][p[0]][p[1]]) - set(ids_of["E"][p[0]][p[1]])]
        block["E_lost_vs_D"] = lost
        gold_lost = [p[0] + f"/r{p[1] + 1}" for p in pairs
                     if per_case["E"][p[0]][p[1]]["strict"]["RecallAll"]
                     < per_case["D"][p[0]][p[1]]["strict"]["RecallAll"]]
        block["E_lost_required_vs_D"] = gold_lost
        block["F_added"] = {"cases": len({p[0] for p in pairs if len(ids_of["F"][p[0]][p[1]])
                                          > len(ids_of["E"][p[0]][p[1]])}),
                            "meanAdded": round(mean([len(ids_of["F"][c][i]) - len(ids_of["E"][c][i])
                                                     for c, i in pairs]), 2)}
        block["meanLegalCount"] = {c: round(mean([len(ids) for lists in ids_of[c].values() for ids in lists]), 2)
                                   for c in CONDITIONS}
        block["maxScoreDrift"] = max(r["maxScoreDrift"] for k, r in rerank.items() if k[0] == name)
        block["retriedCases"] = sum(runs[rep][cid]["attempts"] > 1 for rep in REPS for cid in cases)
        summary[name] = block
        for cid in cases:
            case_rows.append({"set": name, "caseId": cid, "query": cases[cid]["query"],
                              "required": [sorted(u["relevant"]) for u in evidence_units(cases[cid])],
                              "rankings": {c: ids_of[c][cid] for c in CONDITIONS},
                              "scores": {c: per_case[c][cid] for c in CONDITIONS}})

    scores = read_rows(args.out_dir / "rerank_scores.jsonl")
    over = [s for s in scores if s["tokens"] > RERANK_MAX_LENGTH]
    result = {"artifact": "search_method_comparison", "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "indexVersion": INDEX_VERSION, "asOfDate": AS_OF, "options": OPTIONS, "allChecksPassed":
              all(c["ok"] for c in checks), "checks": checks,
              "truncation": {"pairs": len(scores), "pairsOver512": len(over),
                             "chunks": len({s["chunkId"] for s in scores}),
                             "chunksOver512": len({s["chunkId"] for s in over})},
              "bootstrap": {"resamples": BOOTSTRAP_N, "seed": BOOTSTRAP_SEED}, "sets": summary}
    with (args.out_dir / "case_scores.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in case_rows)
    (args.out_dir / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for item in checks:
        print("통과" if item["ok"] else "실패", item["check"], "" if item["ok"] else item["detail"])
    for name, block in summary.items():
        for cond in CONDITIONS:
            s = block["strict"][cond]
            print(name, cond, {m: s[m]["rate"] for m in METRICS}, block["latency"][cond]["meanMs"])
    return 0 if result["allChecksPassed"] else 1


# ---------------------------------------------------------------- 부록: 판정 조항 안에서만 찾는 A~C
def random_hit(pool: int, relevant: int, k: int) -> float:
    """후보 pool개를 아무렇게나 늘어놓았을 때 상위 k개에 정답이 하나라도 들 확률."""
    return 1 - math.comb(pool - relevant, k) / math.comb(pool, k) if pool >= k else float(relevant > 0)


def run_judgment(args) -> int:
    """찾는 범위만 판정 조항(별표 1·법 제8조)으로 좁혀 A~C를 다시 잰다. 질문은 광고 원문 그대로이고 LLM·규칙·그래프는 쓰지 않는다."""
    os.environ.update(OPTIONS)
    os.environ["OPENAI_API_KEY"] = "blocked-in-this-measurement"
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from scripts.run_retrieval_poc import load_cases
    from scripts.score_search_eval_100 import evidence_units, score_ranking
    from src.retrieval.bm25_retriever import file_sha256
    from src.retrieval.search_evidence import initialize_search

    out = args.out_dir / "judgment_only.jsonl"
    warnings = WarningLog()
    logging.getLogger().addHandler(warnings)
    service = initialize_search(INDEX_VERSION, graph_expansion=False, legal_strategy=STRATEGY, retriever="neo4j_fused")
    bundle = service._bundle(service._default_version)
    vector = bundle.retriever.dense
    vector.expand_graph = False
    options = dict(scope="law", as_of_date=AS_OF, date_policy="IN_FORCE", allowed_chunk_ids=bundle.judgment_ids)
    retrievers = {"A": bundle.retriever.bm25, "B": vector, "C": bundle.retriever}

    def ranked(name, text, k):
        with bundle.encoder_lock:
            return [h.chunk_id for h in retrievers[name].search(text, k=k, **options)]

    sets = {name: load_cases("all", path)[: args.limit] for name, path in SETS.items()}
    # 기준일에 시행 중인 판정 조항만 남은 실제 후보 (벡터 검색은 후보를 모두 순위에 넣는다)
    pool = ranked("B", sets["ad78"][0]["query"], len(bundle.judgment_ids))
    write_info(args.out_dir / "run_info.jsonl", {
        "stage": "judgment", "limit": args.limit, "git": git_state(), "machine": machine_info(), "options": OPTIONS,
        "asOfDate": AS_OF, "datePolicy": "IN_FORCE", "judgmentIds": len(bundle.judgment_ids), "pool": sorted(pool),
        "evalSha256": {name: file_sha256(path) for name, path in SETS.items()}})
    done = {(r["set"], r["caseId"]) for r in read_rows(out)}
    for name, cases in sets.items():
        for case in cases:
            if (name, case["case_id"]) in done:
                continue
            for _ in range(3):
                warnings.messages.clear()
                fallback_before = vector.fallback_count
                row = {cond: ranked(cond, case["query"], 10) for cond in "ABC"}
                if not warnings.messages and vector.fallback_count == fallback_before:
                    break
                append_row(args.out_dir / "retried.jsonl", {"set": name, "stage": "judgment", "caseId": case["case_id"],
                                                            "problems": list(warnings.messages) or ["dense-fallback"]})
                time.sleep(65)
            else:
                raise SystemExit(f"{case['case_id']}: 3번 재도 문제가 남아 멈춥니다")
            append_row(out, {"set": name, "caseId": case["case_id"], **row})

    rows = {(r["set"], r["caseId"]): r for r in read_rows(out)}
    texts = load_texts({i for r in rows.values() for cond in "ABC" for i in r[cond]})
    summary = {"artifact": "judgment_only_comparison", "poolSize": len(pool), "sets": {}}
    for name, cases in sets.items():
        gold = {c["case_id"]: set().union(*[u["relevant"] for u in evidence_units(c)]) & set(pool) for c in cases}
        per_case = {cond: {c["case_id"]: [{"strict": full_metrics(score_ranking(
            c, [(i, texts[i]) for i in rows[name, c["case_id"]][cond]])["strict"])}] for c in cases} for cond in "ABC"}
        comparisons = {}
        for before, after in (("A", "C"), ("B", "C"), ("A", "B")):
            comparisons[f"{before}→{after}"] = {}
            for metric in ("Hit@5", "MRR", "allRequiredFound"):
                x, y = ({cid: r[0]["strict"][metric] for cid, r in per_case[c].items()} for c in (before, after))
                comparisons[f"{before}→{after}"][metric] = {
                    **changed_cases(x, y), "bootstrap95": paired_bootstrap([y[c] - x[c] for c in x])}
        summary["sets"][name] = {
            "n": len(cases), "casesWithGoldInPool": sum(bool(g) for g in gold.values()),
            "randomHit@5": round(mean([random_hit(len(pool), len(g), 5) for g in gold.values()]), 4),
            "randomHit@10": round(mean([random_hit(len(pool), len(g), 10) for g in gold.values()]), 4),
            "strict": {cond: {m: {"rate": round(mean([r[0]["strict"][m] for r in block.values()]), 4),
                                  "sum": round(sum(r[0]["strict"][m] for r in block.values()), 4)} for m in METRICS}
                       for cond, block in per_case.items()},
            "comparisons": comparisons}
    (args.out_dir / "judgment_only_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                             encoding="utf-8")
    print("판정 조항 후보", len(pool))
    for name, block in summary["sets"].items():
        print(name, block["n"], "후보에 정답 있음", block["casesWithGoldInPool"], "무작위 Hit@5", block["randomHit@5"])
        for cond in "ABC":
            print(name, cond, {m: v["sum"] if m != "MRR" else v["rate"] for m, v in block["strict"][cond].items()})
    return 0


# ---------------------------------------------------------------- 부록: 운영 검색(E)에서 BM25나 벡터를 뺀 비교
ABLATION_SETS = {**SETS, "newexp": DATA / "search_new_expression_candidates_v1.jsonl",
                 **{f"newexpLlm{rep}": DATA / "search_new_expression_candidates_v1.jsonl" for rep in REPS}}
NO_LLM_SETS = ("newexp",)  # guarded_v18(운영 전략에서 LLM 질문만 뺀 것)로 잰다
NEW_EXPRESSION = DATA / "search_baseline" / "new_expression_20261229"  # newexpLlm<회차>는 여기 저장한 LLM 답을 쓴다
ABLATIONS = {"hybrid": None, "vectorOnly": "bm25", "bm25Only": "dense"}  # 이름 → 결과를 비울 검색기


class EmptyRetriever:
    """아무것도 찾지 않는 검색기. RRF에 빈 순위를 주므로 남은 쪽의 순서가 그대로 쓰인다."""

    def __init__(self, original):
        self._original = original

    def search(self, *_, **__):
        return []

    def __getattr__(self, name):
        return getattr(self._original, name)


def run_ablation(args) -> int:
    """운영 검색 E의 나머지는 그대로 두고 BM25나 벡터 검색 결과만 비운다. 1회차 LLM 답을 쓴다.

    예시 문구 비교(example_ranking)는 하이브리드 검색과 별개의 규칙이라 bm25Only에서도 임베딩을 쓴다.
    """
    work = ROOT / "tmp" / "method_compare_llm" / "ablation"
    if args.set in NO_LLM_SETS:  # LLM에 묻지 않는 전략. 실수로 묻더라도 빈 파일과 막힌 연결만 보게 한다
        strategy, cache = "guarded_v18", work / f"empty_{(args.shard or 'all').replace('/', 'of')}.jsonl"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("", encoding="utf-8")
    elif args.set.startswith("newexp"):
        strategy, cache = STRATEGY, work / f"{args.set}_{(args.shard or 'all').replace('/', 'of')}.jsonl"
        cache.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(NEW_EXPRESSION / f"llm_answers_r{args.set[-1]}.jsonl", cache)
    else:
        strategy, (_, cache) = STRATEGY, prepare_llm_cache(args.set, 1, work)
    options = {**OPTIONS, "SEARCH_LEGAL_STRATEGY": strategy,
               **({"DENSE_VECTOR_BACKEND": "numpy"} if args.local_index else {})}
    os.environ.update(options)
    os.environ["SEARCH_LLM_CACHE"] = str(cache)
    os.environ["OPENAI_API_KEY"] = "blocked-in-this-measurement"
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from scripts.run_retrieval_poc import load_cases
    from src.retrieval.bm25_retriever import file_sha256
    from src.retrieval.search_evidence import initialize_search

    path = ABLATION_SETS[args.set]
    out = args.out_dir / f"ablation_{args.set}.jsonl"
    cases = load_cases("all", path)[: args.limit]
    if args.shard:
        part, total = map(int, args.shard.split("/"))
        cases, out = cases[part::total], out.with_name(f"{out.stem}_part{part}.jsonl")
    done = {r["caseId"] for r in read_rows(out)}
    warnings = WarningLog()
    logging.getLogger().addHandler(warnings)
    service = initialize_search(INDEX_VERSION, graph_expansion=True, legal_strategy=strategy, retriever="neo4j_fused")
    if service.graph is None:
        raise SystemExit("그래프 접속 정보가 없습니다")
    bundle = service._bundle(service._default_version)
    fused, vector = bundle.retriever, bundle.retriever.dense
    originals = {"bm25": fused.bm25, "dense": fused.dense}
    llm = service._llm_hypothesizer()
    llm._client = BlockedOpenAI()
    if Path(llm.cache_path) != cache:
        raise SystemExit("LLM 답 저장 파일이 복사본이 아닙니다")
    cache_sha = file_sha256(cache)
    write_info(args.out_dir / "run_info.jsonl", {
        "stage": "ablation", "set": args.set, "shard": args.shard, "strategy": strategy, "limit": args.limit, "git": git_state(), "machine": machine_info(),
        "evalSha256": file_sha256(path), "asOfDate": AS_OF, "datePolicy": "IN_FORCE", "options": options,
        "useProductFacts": True, "llmAnswersSha256": cache_sha, "conditions": ABLATIONS})

    def measure(case, name):
        for side, retriever in originals.items():
            setattr(fused, side, EmptyRetriever(retriever) if side == ABLATIONS[name] else retriever)
        bundle.dense.embedder._saved_query.cache_clear()
        request = build_request(case)
        begin = time.perf_counter()
        payload = service.search_evidence(request).model_dump(mode="json")
        ms = round((time.perf_counter() - begin) * 1000, 1)
        return {"status": payload["status"], "ms": ms,
                "legal": [r["chunkId"] for r in payload["results"] if r["evidenceType"] == "LEGAL_PROVISION"]}

    for name in ABLATIONS:
        measure(cases[0], name)  # 준비 운동
    for index, case in enumerate(cases):
        if case["case_id"] in done:
            continue
        for attempt in range(3):
            warnings.messages.clear()
            fallback_before = vector.fallback_count
            order = list(ABLATIONS)[index % 3:] + list(ABLATIONS)[:index % 3]  # 먼저 재는 조건을 돌아가며 바꾼다
            row = {name: measure(case, name) for name in order}
            if BlockedOpenAI.calls:
                raise SystemExit(f"{case['case_id']}: 저장된 LLM 답이 없어 멈춥니다")
            problems = [*warnings.messages, *(f"{n}={r['status']}" for n, r in row.items()
                                              if r["status"] in ("FAILED", "PARTIAL"))]
            if vector.fallback_count != fallback_before:
                problems.append("dense-fallback")
            if not problems:
                break
            append_row(args.out_dir / "retried.jsonl", {"set": args.set, "stage": "ablation", "attempt": attempt + 1,
                                                        "caseId": case["case_id"], "problems": problems})
            print("다시 잽니다", case["case_id"], problems, flush=True)
            time.sleep(65)
        else:
            raise SystemExit(f"{case['case_id']}: 3번 재도 문제가 남아 멈춥니다 {problems}")
        append_row(out, {"caseId": case["case_id"], "attempts": attempt + 1, **row})
        print(case["case_id"], {n: r["ms"] for n, r in row.items()}, flush=True)
    if file_sha256(cache) != cache_sha or llm.calls or llm.failures:
        raise SystemExit("LLM 답 저장 파일이 바뀌었거나 새 호출·실패가 있습니다")
    return 0 if args.shard else score_ablation(args, cases, out)


def score_ablation(args, cases: list[dict], out: Path) -> int:
    from scripts.score_search_eval_100 import score_ranking
    rows = {r["caseId"]: r for r in read_rows(out)}
    texts = load_texts({i for r in rows.values() for name in ABLATIONS for i in r[name]["legal"]})
    per_case = {name: {c["case_id"]: full_metrics(score_ranking(
        c, [(i, texts[i]) for i in rows[c["case_id"]][name]["legal"]])["strict"]) for c in cases} for name in ABLATIONS}
    saved = {r["caseId"]: r["E"]["legal"] for r in read_rows(args.out_dir / f"search_{args.set}_r1.jsonl")}
    different = [cid for cid in per_case["hybrid"] if cid in saved and rows[cid]["hybrid"]["legal"] != saved[cid]]
    summary = {"artifact": "production_retriever_ablation", "set": args.set, "n": len(cases), "llmRep": 1,
               "hybridDifferentFromE_r1": different, "strict": {}, "comparisons": {}, "latency": {}}
    for name, block in per_case.items():
        summary["strict"][name] = {m: {"rate": round(mean([r[m] for r in block.values()]), 4),
                                       "sum": round(sum(r[m] for r in block.values()), 4)} for m in METRICS}
        summary["latency"][name] = latency([[rows[cid][name]["ms"] for cid in block]])
    for before in ("vectorOnly", "bm25Only"):
        entry = summary["comparisons"][f"{before}→hybrid"] = {}
        for metric in ("Hit@1", "Hit@5", "MRR", "allRequiredFound"):
            x, y = ({cid: r[metric] for cid, r in per_case[c].items()} for c in (before, "hybrid"))
            entry[metric] = {**changed_cases(x, y), "bootstrap95": paired_bootstrap([y[c] - x[c] for c in x])}
    (args.out_dir / f"ablation_{args.set}_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("이전 E 1회차와 다른 문항", different)
    for name in ABLATIONS:
        print(args.set, name, {m: v["sum"] if m != "MRR" else v["rate"] for m, v in summary["strict"][name].items()},
              summary["latency"][name]["meanMs"])
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=("search", "rerank", "score", "judgment", "ablation"))
    parser.add_argument("--set", choices=tuple(ABLATION_SETS))
    parser.add_argument("--shard", help="ablation을 나눠 잴 때 '0/2'처럼. 채점은 합친 뒤 따로 한다")
    parser.add_argument("--local-index", action="store_true",
                        help="ablation에서 pgvector 대신 tmp/retrieval/dense의 같은 색인을 쓴다 (벡터 검색은 그대로 Neo4j)")
    parser.add_argument("--rep", type=int, choices=REPS)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="앞에서부터 이 수만 (시험 실행)")
    args = parser.parse_args(argv)
    args.out_dir = args.out_dir.resolve()
    if args.stage == "search" and not (args.set and args.rep):
        parser.error("search에는 --set과 --rep이 필요합니다")
    if args.stage != "ablation" and (args.shard or args.local_index or (args.set and args.set not in SETS)):
        parser.error("--shard와 newexp는 ablation에서만 씁니다")
    if args.stage == "ablation" and not args.set:
        parser.error("ablation에는 --set이 필요합니다")
    return {"search": run_search, "rerank": run_rerank, "score": run_score, "judgment": run_judgment,
            "ablation": run_ablation}[args.stage](args)


if __name__ == "__main__":
    raise SystemExit(main())
