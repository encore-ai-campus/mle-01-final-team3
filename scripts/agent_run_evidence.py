"""Agent 경로 실행이 실제 모델 서버(vLLM)를 호출했다는 증빙을 실행 결과 폴더에서 뽑는다. 인증 정보는 읽기만 하고 저장하지 않는다.

  python -m scripts.agent_run_evidence --run-dir <run_agent_abcd 결과> --env-file .env --out <증빙 json>
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _count(values) -> dict:
    out: dict = {}
    for v in values:
        out[str(v)] = out.get(str(v), 0) + 1
    return out


def collect(run_dir: Path, env_file: Path, query_server: bool = True) -> dict:
    env = dotenv_values(env_file)
    base = (os.environ.get("AGENT_MODEL_BASE_URL") or env.get("AGENT_MODEL_BASE_URL") or "").strip()  # 환경변수가 우선(실행 때와 같은 주소)
    parts = urlsplit(base)
    evidence = {"servingAddress": f"{parts.scheme}://{parts.hostname}:{parts.port}{parts.path}",  # 계정·키 없음
                "addressNote": "로컬 포트는 RunPod vLLM으로 가는 SSH 터널" if parts.hostname in ("127.0.0.1", "localhost") else None}
    if query_server:
        response = httpx.get(base.rstrip("/") + "/models", headers={"Authorization": f"Bearer {(env.get('AGENT_MODEL_API_KEY') or '').strip()}"}, timeout=10)
        evidence["serverModelsHttpStatus"] = response.status_code
        evidence["servedModels"] = [{"alias": m["id"], "root": m.get("root"), "maxModelLen": m.get("max_model_len"),
                                     "ownedBy": m.get("owned_by")} for m in response.json().get("data", [])]
        root = (evidence["servedModels"] or [{}])[0].get("root") or ""
        evidence["revisionFromRoot"] = root.rstrip("/").rsplit("/", 1)[-1] or None
    calls = _read(run_dir / "agent_model_calls.jsonl")
    made = [c for c in calls if c["call"]]
    responses = [c["call"].get("response") or {} for c in made]
    ids = [r.get("id") for r in responses if r.get("id")]
    evidence["agentHttpCalls"] = len(made)
    evidence["agentHttpCallsByCondition"] = _count(c["condition"] for c in made)
    evidence["httpStatusCounts"] = _count(c["call"].get("httpStatus") for c in made)
    evidence["responseModelFieldCounts"] = _count(r.get("model") for r in responses)
    evidence["uniqueChatCompletionIds"] = len(set(ids))  # 서버가 매 호출마다 발급한 id. Mock이면 고정값이다
    evidence["chatCompletionIdPrefixes"] = _count(i.rsplit("-", 1)[0] for i in ids)
    seconds = [c["call"]["seconds"] for c in made]
    evidence["modelSeconds"] = {"mean": round(statistics.fmean(seconds), 3), "p50": round(statistics.median(seconds), 3),
                                "p95": round(sorted(seconds)[max(0, int(len(seconds) * 0.95) - 1)], 3), "min": min(seconds), "max": max(seconds)}
    pt = [(r.get("usage") or {}).get("prompt_tokens", 0) for r in responses]
    ct = [(r.get("usage") or {}).get("completion_tokens", 0) for r in responses]
    evidence["tokens"] = {"inputTotal": sum(pt), "outputTotal": sum(ct), "inputMean": round(statistics.fmean(pt), 1),
                          "outputMean": round(statistics.fmean(ct), 1), "inputMax": max(pt), "inputOver4096": sum(p > 4096 for p in pt)}
    runs = _read(run_dir / "agent_runs.jsonl")
    evidence["agentRunStatus"] = _count(f"{r['condition']}:{r['errorCode'] or r['runStatus']}" for r in runs)
    decisions, guard = {}, {}
    for condition_dir in sorted((run_dir / "scored").iterdir()):
        if not condition_dir.is_dir():
            continue
        rows = _read(condition_dir / "scored_predictions.jsonl")
        decisions[condition_dir.name] = _count((r.get("prediction") or {}).get("decision") or "REJECTED" for r in rows)
        guard[condition_dir.name] = _count((r.get("rejected") or "ACCEPTED") for r in rows)
    evidence["scoredDecisionCounts"] = decisions
    evidence["scorerRejections"] = guard
    summary = json.loads((run_dir / "agent_summary.json").read_text(encoding="utf-8"))
    evidence["scorerVsAgentGuardMismatches"] = summary.get("scorerVsAgentGuardMismatches")
    manifest = json.loads((run_dir / "scored" / "run_manifest.json").read_text(encoding="utf-8")) if (run_dir / "scored" / "run_manifest.json").is_file() else {}
    evidence["gitCommit"] = (manifest.get("servingState") or {}).get("gitCommit") or summary.get("environment", {}).get("gitCommit")
    return evidence


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--env-file", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out}가 이미 있습니다 (덮어쓰지 않음)")
    args.out.write_text(json.dumps(collect(args.run_dir, args.env_file), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
