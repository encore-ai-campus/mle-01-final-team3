"""Agent 실행 경로로 A/B/C/D를 평가한다 (판정 프롬프트 선택 + R3b 보완 검색은 Supervisor 실험 옵션).

모델 직접 호출 평가(scripts/evaluate_cp08_conditions.py)와 같은 입력·지표·분모를 쓰되, 모델 요청은 Agent 코드가 만든다.
표본마다 운영 ReviewJob을 만들어 retrieval_evidence.evaluate_with_search → fixed_review.judge_with_http로 판정한다
(가드레일·실패 처리 포함). 저장된 Agent 요청·응답을 기존 채점기(run_conditions)에 그대로 넘겨 채점한다.

  A: baseline 프롬프트        B: cot 프롬프트
  C: baseline + R3b 보완검색   D: cot + R3b 보완검색   (C/D의 보완 검색은 표본당 최대 1회)

--mode
  replay   최초·보완 검색 모두 저장된 스냅샷을 재생 (고정 Replay. 모델 직접 호출 결과와 같은 입력)
  dynamic  최초 검색은 스냅샷, R3b 판단과 보완 검색(annex_items)은 Supervisor가 실제로 호출
  live     최초 검색도 실제로 호출 (표본별로 한 번만 호출해 A/B/C/D가 같은 최초 근거를 공유). 고정 Replay와 별도 실험

정답(validation_targets)은 모델 호출과 검색 판단이 끝난 뒤 채점 단계에서만 읽는다.
API 키는 출력·저장하지 않는다.

  uv run python -m scripts.run_agent_abcd --dataset-dir <experiment_conditions> --labels-dir <evaluation_labels> \\
      --mode replay --out-dir results/agent-replay-20261208 [--ids M0234 M0271] [--compare-dir <직접 호출 결과>/ABCD]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

from scripts.evaluate_cp08_conditions import CONDITION_FILES, ConditionEvalError, run_conditions
from src.model.build_finetune_data import make_job
from src.retrieval.search_snapshot import ReplaySearch, read_jsonl, response_json, sha256_json, snapshot_record, write_jsonl
from src.supervisor.experiment_options import R3bSupplement
from src.supervisor.fixed_review import judge_with_http, response_schema
from src.supervisor.retrieval_evidence import evaluate_with_search, retrieval_request

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SNAPSHOT_DIR = ROOT / "data" / "data_evaluation" / "cot_react" / "judge_cp07_val64"
CONDITIONS = {"A": ("baseline", False), "B": ("cot", False), "C": ("baseline", True), "D": ("cot", True)}


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8")


def _messages_key(messages: list[dict]) -> str:
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


class RecordingClient:
    """judge_with_http가 쓰는 httpx 클라이언트를 감싸 요청 본문·응답·소요 시간을 기록한다 (인증 헤더는 기록하지 않는다)."""

    def __init__(self, client: httpx.Client):
        self.client, self.calls = client, []

    def post(self, url, **kwargs):
        record = {"request": kwargs.get("json")}
        self.calls.append(record)
        started = time.perf_counter()
        try:
            response = self.client.post(url, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 기록 후 그대로 올려 Agent 실패 처리(MODEL_FAILED)에 맡긴다
            record.update(seconds=round(time.perf_counter() - started, 4), error=f"{type(exc).__name__}: {exc}")
            raise
        record.update(seconds=round(time.perf_counter() - started, 4), httpStatus=response.status_code)
        try:
            record["response"] = response.json()
        except ValueError:
            record["responseText"] = response.text[:500]
        return response


class CachingSearch:
    """live 모드: 요청당 검색기를 한 번만 호출하고, A/B/C/D가 같은 최초 근거를 쓰게 한다."""

    def __init__(self, search):
        self.search, self.cache, self.records, self.calls = search, {}, [], 0

    def __call__(self, request):
        key = sha256_json(request)
        if key not in self.cache:
            started = time.perf_counter()
            self.calls += 1
            response = response_json(self.search(request))
            self.cache[key] = response
            self.records.append(snapshot_record(request["requestId"].split(":")[0], request, response,
                                                extra={"elapsedMs": round((time.perf_counter() - started) * 1000, 1)}))
        return copy.deepcopy(self.cache[key])


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def build_search_backends(args, initial_records, retry_records):
    """(최초 검색 함수, 보완 검색 lookup 팩토리, 환경 기록, 종료 후 검증 함수)."""
    environment = {"mode": args.mode}
    if args.mode == "replay":
        initial = ReplaySearch(initial_records)
        retry = ReplaySearch(retry_records)
        environment["search"] = "snapshot replay (initial + annex probe)"
        return initial, (lambda: (lambda query, _heads: retry(query))), environment, lambda: {
            "initialReplayMisses": initial.misses, "retryReplayMisses": retry.misses}
    from src.retrieval.search_evidence import initialize_search, search_evidence  # 검색 의존성은 dynamic/live에서만 부른다
    started = time.perf_counter()
    paths = {}
    if getattr(args, "chunk_root", None):  # 청크·구조화 레코드가 있는 다른 작업 폴더(읽기만 한다)
        paths = {"chunk_path": Path(args.chunk_root) / "data" / "data_chunking" / "text_chunks.jsonl", "source_root": Path(args.chunk_root)}
    service = initialize_search(args.index_version, graph_expansion=not args.no_graph, legal_strategy=args.legal_strategy, **paths)
    environment["serviceInitSeconds"] = round(time.perf_counter() - started, 2)
    environment.update(
        indexVersion=getattr(service, "resolved_index_version", None) or args.index_version,
        legalStrategy=args.legal_strategy, graphExpansion=not args.no_graph,
        denseVectorBackend=os.environ.get("DENSE_VECTOR_BACKEND", "numpy"),
        neo4jDatabase=os.environ.get("NEO4J_DATABASE"), retrieverBackend=type(service).__name__)
    probe_by_id = {}

    def lookup_factory():
        def lookup(query, heads):
            response = response_json(service.annex_items(query, heads))
            probe_by_id[str(query["requestId"])] = response  # 요청 ID 전체로 구분(C·D가 같은 표본을 각각 호출하면 마지막 응답)
            return response
        return lookup

    if args.mode == "dynamic":
        initial = ReplaySearch(initial_records)
        environment["search"] = "initial: snapshot replay; supplement: live annex_items"
        return initial, lookup_factory, environment, lambda: {"initialReplayMisses": initial.misses,
                                                              "liveRetryResponses": probe_by_id}
    live = CachingSearch(search_evidence)
    environment["search"] = "initial: live search_evidence (captured once per sample); supplement: live annex_items"
    return live, lookup_factory, environment, lambda: {"liveInitialCalls": live.calls, "liveInitialRecords": live.records,
                                                       "liveRetryResponses": probe_by_id}


def run_agent_path(args) -> Path:
    out_dir = Path(args.out_dir)
    if out_dir.exists():
        raise SystemExit(f"{out_dir}가 이미 있습니다 (덮어쓰지 않음)")
    dataset_dir, labels_dir = Path(args.dataset_dir), Path(args.labels_dir)
    manifest = _read(dataset_dir / "per_case_experiment_manifest.jsonl")
    frozen = {c: _read(dataset_dir / name) for c, name in CONDITION_FILES.items()}
    inputs = {r["id"]: r for r in _read(labels_dir / "validation_inputs.jsonl")}
    ids = [m["id"] for m in manifest]
    if args.ids:
        unknown = [i for i in args.ids if i not in ids]
        if unknown:
            raise SystemExit(f"Validation 표본에 없는 ID: {unknown}")
        ids = [i for i in ids if i in set(args.ids)]
    if any(r.get("split", "validation") != "validation" for r in inputs.values()):
        raise SystemExit("Validation 이외의 표본이 포함되어 있습니다")
    index_of = {m["id"]: n for n, m in enumerate(manifest)}
    snapshot_dir = Path(args.snapshot_dir)
    initial_records = read_jsonl(snapshot_dir / "initial_search" / "initial_search.jsonl", "initial_search")
    retry_records = read_jsonl(snapshot_dir / "diagnostics" / "retry_probe_annex_items.jsonl", "retry_search_probe")

    load_dotenv(args.env_file)
    base_url, model = os.environ.get("AGENT_MODEL_BASE_URL"), os.environ.get("AGENT_MODEL_NAME")
    api_key = os.environ.get("AGENT_MODEL_API_KEY", "")
    if not base_url or not model:
        raise SystemExit("AGENT_MODEL_BASE_URL과 AGENT_MODEL_NAME이 필요합니다 (.env)")
    initial_search, lookup_factory, environment, finish = build_search_backends(args, initial_records, retry_records)
    from urllib.parse import urlsplit
    parts = urlsplit(base_url)
    environment["modelServingAddress"] = f"{parts.scheme}://{parts.hostname}:{parts.port}{parts.path}"  # 계정·키 제외

    out_dir.mkdir(parents=True)
    runs, supplements = {}, {}
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with (getattr(args, "http_client", None) or httpx.Client(timeout=60)) as http:  # http_client는 테스트용 주입
        for condition in args.conditions:
            variant, uses_supplement = CONDITIONS[condition]
            for row_id in ids:
                row = inputs[row_id]
                job = make_job(row)
                recorder = RecordingClient(http)

                def judge(job_, search_, recorder=recorder, variant=variant):
                    return judge_with_http(recorder, base_url, model, job_, search_, api_key, prompt_variant=variant)

                supplement = R3bSupplement(lookup_factory()) if uses_supplement else None
                began = time.perf_counter()
                completion = evaluate_with_search(job, initial_search, judge, date.fromisoformat(row["asOfDate"]),
                                                  supplement=supplement)
                runs[condition, row_id] = {
                    "id": row_id, "condition": condition, "promptVariant": variant, "supplementEnabled": uses_supplement,
                    "runStatus": completion["runStatus"], "errorCode": (completion.get("error") or {}).get("code"),
                    "agentSeconds": round(time.perf_counter() - began, 4), "modelCalls": len(recorder.calls),
                    "call": recorder.calls[0] if recorder.calls else None,
                    "supplement": supplement.traces[0] if supplement and supplement.traces else None}
                print(f"{condition} {row_id} {completion['runStatus']} {runs[condition, row_id]['errorCode'] or ''} "
                      f"{runs[condition, row_id]['agentSeconds']}s", flush=True)
    backend_report = finish()
    live_calls = sum((r["supplement"] or {}).get("calls", 0) for r in runs.values()) if args.mode != "replay" else 0
    live_calls += backend_report.get("liveInitialCalls", 0)

    # ---- 채점 입력: Agent가 실제로 보낸 요청(프롬프트)과 고정 정답 완성문으로 조건 파일을 만든다 ----
    scoring = out_dir / "scoring_inputs"
    (scoring / "labels").mkdir(parents=True)
    targets = {r["id"]: r for r in _read(labels_dir / "validation_targets.jsonl")}  # 정답은 여기서 처음 읽는다
    (scoring / "labels" / "validation_inputs.jsonl").write_text(
        "".join(json.dumps(inputs[i], ensure_ascii=False) + "\n" for i in ids), encoding="utf-8")
    (scoring / "labels" / "validation_targets.jsonl").write_text(
        "".join(json.dumps(targets[i], ensure_ascii=False) + "\n" for i in ids), encoding="utf-8")
    case_rows, queue, equivalence = [], [], []
    for row_id in ids:
        meta = copy.deepcopy(manifest[index_of[row_id]])
        trace = (runs.get(("C", row_id)) or {}).get("supplement") if "C" in args.conditions else None
        if trace is not None and args.mode != "replay":  # 동적 모드: R3b 판단·보완 결과는 Supervisor가 낸 값을 쓴다
            meta.update(R3bTriggered=trace["fired"], headChunkIds=trace["headChunkIds"], annexItemSearchCalls=trace["calls"],
                        annexItemSearchStatus=trace["status"], newUniqueLegalResultCount=trace["newUniqueLegalResultCount"],
                        reactController={"action": "annex_item_search" if trace["fired"] else "none",
                                         "headChunkIds": trace["headChunkIds"], "calls": trace["calls"],
                                         "status": trace["status"], "outcome": trace["outcome"],
                                         "newUniqueLegalResultCount": trace["newUniqueLegalResultCount"]})
        for flag, reason, group in (("modelCallExpectedA", "productionSkipReasonA", "AB"), ("modelCallExpectedC", "productionSkipReasonC", "CD")):
            made = [runs[c, row_id]["modelCalls"] > 0 for c in args.conditions if c in group and (c, row_id) in runs]
            if made:
                meta[flag] = made[0]
                if not made[0]:
                    code = next(runs[c, row_id]["errorCode"] for c in args.conditions if c in group)
                    meta[reason] = f"Agent {code}: 모델 호출 없음"
        case_rows.append(meta)
    for condition in args.conditions:
        rows = []
        for row_id in ids:
            base = frozen[condition][index_of[row_id]]
            run = runs[condition, row_id]
            call = run["call"]
            prompt = call["request"]["messages"] if call else base["prompt"]
            rows.append({"prompt": prompt, "completion": base["completion"]})
            if call:
                response = call.get("response") or {"error": call.get("error") or call.get("responseText") or f"HTTP {call.get('httpStatus')}",
                                                    "failureType": "http_error"}
                response = {**response, "recordedSeconds": call["seconds"]}
                queue.append((prompt, call["request"], response))
            equivalence.append({
                "id": row_id, "condition": condition, "sameMessagesAsDirectCall": bool(call) and call["request"]["messages"] == base["prompt"],
                "sameEvidenceOrderAsDirectCall": bool(call) and _evidence_ids(call["request"]["messages"]) == _evidence_ids(base["prompt"]),
                "agentSeconds": run["agentSeconds"], "inputTokens": ((call or {}).get("response") or {}).get("usage", {}).get("prompt_tokens")})
        _write(scoring / CONDITION_FILES[condition], rows)
    _write(scoring / "per_case_experiment_manifest.jsonl", case_rows)
    source_conditions = dataset_dir / "experiment_conditions.json"
    if source_conditions.is_file():
        (scoring / "experiment_conditions.json").write_bytes(source_conditions.read_bytes())
    for condition in CONDITION_FILES:  # 선택하지 않은 조건 파일은 run_conditions의 행 수 검사를 위해 고정 파일에서 같은 표본만 복사
        if condition not in args.conditions:
            _write(scoring / CONDITION_FILES[condition], [frozen[condition][index_of[i]] for i in ids])
    request_diffs = []

    def send(body):
        prompt, recorded_request, response = queue.pop(0)
        if body["messages"] != prompt:
            raise ConditionEvalError("채점 요청이 Agent가 보낸 요청과 순서가 맞지 않음")
        diff = [key for key in set(body) | set(recorded_request) if body.get(key) != recorded_request.get(key)]
        request_diffs.append(sorted(diff))
        return response

    serving_state = {"agentPath": True, "mode": args.mode, "model": model, "promptVariants": {c: CONDITIONS[c][0] for c in args.conditions},
                     "supplement": {c: CONDITIONS[c][1] for c in args.conditions}, "gitCommit": _git_commit(),
                     "startedAtUtc": started_at, "environment": environment}
    report = run_conditions(scoring, scoring / "labels", out_dir / "scored", model=model, schema=response_schema(), send=send,
                            conditions=list(args.conditions), expected_rows=len(ids), serving_state=serving_state,
                            live_search_calls=live_calls)
    # ---- Agent 단계 기록 ----
    guard = []
    for run in runs.values():
        scored = next(r for r in _read(out_dir / "scored" / run["condition"] / "scored_predictions.jsonl") if r["id"] == run["id"])
        agent_ok = run["runStatus"] == "SUCCEEDED"
        engine_ok = scored["prediction"] is not None
        if run["modelCalls"] and agent_ok != engine_ok:
            guard.append({"id": run["id"], "condition": run["condition"], "agent": run["errorCode"] or "SUCCEEDED",
                          "scorer": scored.get("rejected")})
    _write(out_dir / "agent_runs.jsonl", [{k: v for k, v in r.items() if k != "call"} | {"requestIdentical": None}
                                           for r in runs.values()])
    _write(out_dir / "agent_model_calls.jsonl", [{"id": r["id"], "condition": r["condition"], "call": r["call"]} for r in runs.values()])
    _write(out_dir / "request_equivalence.jsonl", equivalence)
    if backend_report.get("liveRetryResponses"):
        write_jsonl(out_dir / "live_supplement_responses.jsonl", [{"requestId": k, "response": v} for k, v in backend_report["liveRetryResponses"].items()])
    if "liveInitialRecords" in backend_report:
        write_jsonl(out_dir / "live_initial_search.jsonl", backend_report["liveInitialRecords"])
    summary = {
        "mode": args.mode, "rows": len(ids), "conditions": list(args.conditions),
        "agentStatusCounts": {c: _count(r["runStatus"] if not r["errorCode"] else r["errorCode"] for r in runs.values() if r["condition"] == c)
                              for c in args.conditions},
        "supplementOutcomes": {c: _count(r["supplement"]["outcome"] for r in runs.values() if r["condition"] == c and r["supplement"])
                               for c in ("C", "D") if c in args.conditions},
        "supplementCalls": {c: sum(r["supplement"]["calls"] for r in runs.values() if r["condition"] == c and r["supplement"])
                            for c in ("C", "D") if c in args.conditions},
        "scorerVsAgentGuardMismatches": guard,
        "requestMatchesDirectCall": {c: {"sameMessages": sum(e["sameMessagesAsDirectCall"] for e in equivalence if e["condition"] == c),
                                         "sameEvidenceOrder": sum(e["sameEvidenceOrderAsDirectCall"] for e in equivalence if e["condition"] == c),
                                         "rows": sum(e["condition"] == c for e in equivalence)} for c in args.conditions},
        "scoringRequestDifferencesFromAgentRequest": _count(tuple(d) for d in request_diffs),
        "inputTokensOver4096": {c: [e["id"] for e in equivalence if e["condition"] == c and (e["inputTokens"] or 0) > 4096]
                                for c in args.conditions},
        "backend": {k: v for k, v in backend_report.items() if k not in ("liveInitialRecords", "liveRetryResponses")},
        "environment": environment, "overallStatus": report["overallStatus"],
    }
    if "liveRetryResponses" in backend_report and args.mode == "dynamic":
        summary["probeComparison"] = _probe_comparison(backend_report["liveRetryResponses"], retry_records)
    if args.compare_dir:
        summary["comparedWithDirectCall"] = _compare(Path(args.compare_dir), out_dir / "scored", args.conditions, ids)
    (out_dir / "agent_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("mode", "rows", "overallStatus", "supplementCalls", "scorerVsAgentGuardMismatches")},
                     ensure_ascii=False, indent=2))
    return out_dir


def _count(values) -> dict:
    result: dict = {}
    for value in values:
        key = json.dumps(value, ensure_ascii=False) if isinstance(value, tuple) else str(value)
        result[key] = result.get(key, 0) + 1
    return result


def _evidence_ids(messages: list[dict]) -> list[str]:
    return [item["id"] for item in json.loads(messages[-1]["content"])["evidence"]]


def _probe_comparison(live: dict, probes: list[dict]) -> dict:
    """동적 보완 검색 결과(annex_items)와 기존 probe 스냅샷의 결과 청크를 비교한다. 이번 실행에서 호출된 표본만 비교한다."""
    same, different = [], []
    for record in probes:
        got = live.get(record["request"]["requestId"])
        if got is None:
            continue  # 이번 실행 표본이 아니거나 R3b 미발동
        a = [(r["evidenceType"], r["chunkId"]) for r in got["results"]]
        b = [(r["evidenceType"], r["chunkId"]) for r in record["response"]["results"]]
        entry = {"id": record["sampleId"], "liveResults": len(a), "probeResults": len(b), "liveStatus": got.get("status"),
                 "probeStatus": record["response"].get("status"), "onlyLive": [x for x in a if x not in b],
                 "onlyProbe": [x for x in b if x not in a], "sameOrder": a == b,
                 "sameIndexVersion": got.get("indexVersion") == record["response"].get("indexVersion")}
        (same if a == b and entry["sameIndexVersion"] else different).append(entry)
    return {"comparedRows": len(same) + len(different), "identical": len(same), "different": different, "probeRows": len(probes)}


def _compare(direct_dir: Path, agent_dir: Path, conditions, ids) -> dict:
    """모델 직접 호출 결과(PR #139)와 Agent 경로 결과의 표본별 판정·요청 비교."""
    result = {}
    for c in conditions:
        before = {r["id"]: r for r in _read(direct_dir / c / "scored_predictions.jsonl")}
        after = {r["id"]: r for r in _read(agent_dir / c / "scored_predictions.jsonl")}
        decision = lambda r: (r.get("prediction") or {}).get("decision")  # noqa: E731
        result[c] = {"rows": len(ids),
                     "sameDecision": sum(decision(before[i]) == decision(after[i]) for i in ids),
                     "decisionChanged": [{"id": i, "direct": decision(before[i]), "agent": decision(after[i]),
                                          "gold": after[i]["gold"]["decision"]} for i in ids if decision(before[i]) != decision(after[i])],
                     "sameInputTokens": sum(before[i].get("inputTokens") == after[i].get("inputTokens") for i in ids)}
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-dir", type=Path, required=True, help="고정 A/B/C/D 조건 파일과 per_case_experiment_manifest.jsonl이 있는 폴더")
    parser.add_argument("--labels-dir", type=Path, required=True, help="validation_inputs.jsonl, validation_targets.jsonl")
    parser.add_argument("--snapshot-dir", type=Path, default=DEFAULT_SNAPSHOT_DIR)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--mode", choices=("replay", "dynamic", "live"), default="replay")
    parser.add_argument("--conditions", nargs="+", choices=tuple(CONDITIONS), default=list(CONDITIONS))
    parser.add_argument("--ids", nargs="+", help="Smoke용 표본 ID (생략하면 64건 전체)")
    parser.add_argument("--compare-dir", type=Path, help="모델 직접 호출 결과 폴더(…/ABCD)와 표본별로 비교")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--index-version")
    parser.add_argument("--legal-strategy", choices=("guarded_v8", "v7.1"), default="guarded_v8")
    parser.add_argument("--chunk-root", type=Path, help="data/data_chunking이 있는 작업 폴더 (이 워크트리에 없을 때)")
    parser.add_argument("--no-graph", action="store_true", help="그래프 확장 없이 검색 서비스를 초기화")
    args = parser.parse_args(argv)
    try:
        run_agent_path(args)
    except (ConditionEvalError, OSError, ValueError, KeyError) as exc:
        print(f"Agent 경로 A/B/C/D 평가 중단: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
