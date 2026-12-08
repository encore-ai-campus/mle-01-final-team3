"""같은 입력으로 반복 실행한 Agent 평가(run_agent_abcd 결과 폴더) 둘 이상을 표본별로 비교한다.

단계마다 같은지 본다: 최초 검색 근거 → 보완 검색 → 모델 요청 → 모델 원문 응답 → 최종 판정·위반 코드·인용 근거·사유(보고서 본문).
어느 단계에서 처음 달라졌는지 표본마다 기록하고, 실행별 지표도 나란히 적는다.

  python -m scripts.compare_agent_repeat_runs --runs tmp/x/run1 tmp/x/run2 --condition C --out tmp/x/compare.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

METRIC_KEYS = (
    "accuracy", "precision", "recall", "f1", "macroF1", "suitableFalsePositiveRate",
    "representativeCodeAccuracy", "goldEvidenceRetrievalRate", "goldEvidenceCitationRate",
    "invalidOutputRate", "searchFailureRate", "modelFailureRows", "latencyMeanSeconds", "latencyP95Seconds",
)


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _sid(run_id: str) -> str:
    return run_id[4:] if run_id.startswith("run_") else run_id


def _chunks(response: dict | None) -> list[str]:
    return [r.get("chunkId") or r.get("caseId") or r.get("documentId") for r in (response or {}).get("results") or []]


def load_run(run_dir: Path, condition: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in _rows(run_dir / "live_initial_search.jsonl"):
        out.setdefault(_sid(r["sampleId"]), {})["initial"] = _chunks(r.get("response"))
    supp = run_dir / "live_supplement_responses.jsonl"
    if supp.is_file():
        for r in _rows(supp):
            sid = _sid(r["requestId"].split(":")[0])
            out.setdefault(sid, {}).setdefault("supplement", []).append(_chunks(r.get("response")))
    for r in _rows(run_dir / "agent_runs.jsonl"):
        if r["condition"] != condition:
            continue
        d = out.setdefault(r["id"], {})
        d["status"] = r["runStatus"]
        d["seconds"] = r.get("agentSeconds")
        d["supplementOutcome"] = (r.get("supplement") or {}).get("outcome")
    for r in _rows(run_dir / "agent_model_calls.jsonl"):
        if r["condition"] != condition:
            continue
        call = r["call"]
        resp = call.get("response")
        if isinstance(resp, str):
            content = resp
        else:
            content = (((resp or {}).get("choices") or [{}])[0].get("message") or {}).get("content")
        req = call.get("request") or {}
        d = out.setdefault(r["id"], {})
        d.setdefault("requests", []).append(_sha(req.get("messages", req)))
        d.setdefault("raw", []).append(content)
    scored = run_dir / "scored" / condition / "scored_predictions.jsonl"
    ids = [r["id"] for r in _rows(run_dir / "agent_runs.jsonl") if r["condition"] == condition]
    for sid, r in zip(ids, _rows(scored)):
        p = r.get("prediction") or {}
        out[sid].update(
            decision=p.get("decision"), violationCode=p.get("violationCode"),
            evidenceIds=p.get("evidenceIds"), caseIds=p.get("caseIds"), rationale=p.get("rationale"),
            gold=(r.get("gold") or {}).get("decision"),
        )
    return out


STAGES = (
    ("initial", "최초 검색"), ("supplement", "보완 검색"), ("requests", "모델 요청"), ("raw", "모델 원문 응답"),
    ("decision", "판정"), ("violationCode", "위반 코드"), ("evidenceIds", "인용 법령 근거"),
    ("caseIds", "인용 사례"), ("rationale", "사유 문장"),
)


def compare(runs: list[dict[str, dict]]) -> dict:
    ids = sorted(set().union(*[set(r) for r in runs]))
    per_sample, same_counts, first_diff = [], {k: 0 for k, _ in STAGES}, {}
    for sid in ids:
        vals = [r.get(sid, {}) for r in runs]
        diff = [k for k, _ in STAGES if len({_sha(v.get(k)) for v in vals}) > 1]
        for k, _ in STAGES:
            if k not in diff:
                same_counts[k] += 1
        first = diff[0] if diff else None
        first_diff[first or "none"] = first_diff.get(first or "none", 0) + 1
        per_sample.append({
            "id": sid, "gold": vals[0].get("gold"), "status": [v.get("status") for v in vals],
            "differs": diff, "firstDifference": first,
            "decision": [v.get("decision") for v in vals],
            "violationCode": [v.get("violationCode") for v in vals],
            "evidenceIds": [v.get("evidenceIds") for v in vals] if "evidenceIds" in diff else vals[0].get("evidenceIds"),
            "rationale": [v.get("rationale") for v in vals] if "rationale" in diff else None,
            "initial": [v.get("initial") for v in vals] if "initial" in diff else None,
        })
    n = len(ids)
    return {
        "samples": n,
        "sameByStage": {label: f"{same_counts[k]}/{n}" for k, label in STAGES},
        "firstDifferenceStage": {dict(STAGES).get(k, "모두 같음"): v for k, v in first_diff.items()},
        "fullySame": sum(1 for p in per_sample if not p["differs"]),
        "perSample": per_sample,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", nargs="+", type=Path, required=True)
    ap.add_argument("--condition", default="C")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    runs = [load_run(d, a.condition) for d in a.runs]
    result = compare(runs)
    metrics = {}
    for d in a.runs:
        m = json.loads((d / "scored" / a.condition / "metrics.json").read_text(encoding="utf-8"))
        flat = {**m, **(m.get("metrics") or {})}
        metrics[d.name] = {k: flat.get(k) for k in METRIC_KEYS if k in flat} or {k: v for k, v in flat.items() if isinstance(v, (int, float))}
        metrics[d.name]["meanAgentSeconds"] = round(sum(r[s]["seconds"] or 0 for r in [load_run(d, a.condition)] for s in r if "seconds" in r[s]) / max(1, result["samples"]), 2)
    result = {"runs": [str(d) for d in a.runs], "condition": a.condition, "metrics": metrics, **result}
    a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "perSample"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
