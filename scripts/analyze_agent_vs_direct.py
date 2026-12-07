"""Agent 경로 결과와 모델 직접 호출 결과(PR #139)의 입력 정합성·판정 차이를 표본별로 분석한다. 새 추론은 하지 않는다.

  python -m scripts.analyze_agent_vs_direct --agent-dir <run_agent_abcd 결과> --direct-dir <직접 호출 …/ABCD> \\
      --dataset-dir <experiment_conditions> --out <분석 json>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.evaluate_cp08_conditions import CONDITION_FILES


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _user(messages: list[dict]) -> dict:
    return json.loads(messages[-1]["content"])


def input_diff(agent_request: dict | None, frozen_prompt: list[dict]) -> dict:
    """한 표본의 Agent 요청과 직접 호출 프롬프트를 항목별로 비교한다. 같으면 diffFields가 비어 있다."""
    if agent_request is None:
        return {"diffFields": ["NO_AGENT_REQUEST"]}
    a, b = _user(agent_request["messages"]), _user(frozen_prompt)
    fields = []
    if agent_request["messages"][0] != frozen_prompt[0]:
        fields.append("systemPrompt")
    for key in sorted((set(a) | set(b)) - {"evidence"}):
        if a.get(key) != b.get(key):
            fields.append(key)
    ea, eb = a.get("evidence", []), b.get("evidence", [])
    if [e["id"] for e in ea] != [e["id"] for e in eb]:
        fields.append("evidenceIdsOrOrder" if sorted(e["id"] for e in ea) == sorted(e["id"] for e in eb) else "evidenceIds")
    elif ea != eb:
        fields.append("evidenceContent")
    return {"diffFields": fields, "contextDiffers": a.get("context") != b.get("context")}


def _subset_metrics(rows: list[dict]) -> dict:
    def rate(n, d):
        return round(n / d, 4) if d else None
    suitable = [r for r in rows if r["gold"]["decision"] == "SUITABLE"]
    unsuitable = [r for r in rows if r["gold"]["decision"] == "UNSUITABLE"]
    decide = lambda r: (r.get("prediction") or {}).get("decision")  # noqa: E731
    return {"rows": len(rows), "accuracy": rate(sum(decide(r) == r["gold"]["decision"] for r in rows), len(rows)),
            "unsuitableRecall": rate(sum(decide(r) == "UNSUITABLE" for r in unsuitable), len(unsuitable)),
            "suitableFalsePositiveRate": rate(sum(decide(r) == "UNSUITABLE" for r in suitable), len(suitable)),
            "codeAccuracy": rate(sum(bool(r.get("correctCode")) for r in unsuitable), len(unsuitable))}


def analyze(agent_dir: Path, direct_dir: Path, dataset_dir: Path) -> dict:
    calls = {(c["id"], c["condition"]): c["call"] for c in _read(agent_dir / "agent_model_calls.jsonl")}
    manifest = _read(dataset_dir / "per_case_experiment_manifest.jsonl")
    index = {m["id"]: n for n, m in enumerate(manifest)}
    result = {"conditions": {}}
    for condition, name in CONDITION_FILES.items():
        scored_path = agent_dir / "scored" / condition / "scored_predictions.jsonl"
        if not scored_path.is_file():
            continue
        frozen = _read(dataset_dir / name)
        agent = {r["id"]: r for r in _read(scored_path)}
        direct = {r["id"]: r for r in _read(direct_dir / condition / "scored_predictions.jsonl")}
        rows, flips = [], []
        for row_id in agent:
            call = calls.get((row_id, condition))
            diff = input_diff((call or {}).get("request"), frozen[index[row_id]]["prompt"])
            before, after = direct[row_id], agent[row_id]
            d_dec, a_dec = (before.get("prediction") or {}).get("decision"), (after.get("prediction") or {}).get("decision")
            gold = after["gold"]["decision"]
            rows.append({"id": row_id, "diffFields": diff["diffFields"], "matched": not diff["diffFields"],
                         "direct": d_dec, "agent": a_dec, "gold": gold})
            if d_dec != a_dec:
                flips.append({"id": row_id, "direct": d_dec, "agent": a_dec, "gold": gold,
                              "kind": "improved" if a_dec == gold else "regressed" if d_dec == gold else "wrong_to_wrong",
                              "sameInput": not diff["diffFields"], "diffFields": diff["diffFields"]})
        matched = {r["id"] for r in rows if r["matched"]}
        sets = {"all": set(agent), "matched": matched, "unmatched": set(agent) - matched}
        request_settings = {(c["request"].get("temperature"), c["request"].get("max_tokens"),
                             json.dumps(c["request"].get("response_format"), sort_keys=True))
                            for (_, cond), c in calls.items() if cond == condition and c}
        direct_metrics = json.loads((direct_dir / condition / "metrics.json").read_text(encoding="utf-8"))
        agent_metrics = json.loads((agent_dir / "scored" / condition / "metrics.json").read_text(encoding="utf-8"))
        result["conditions"][condition] = {
            "fieldDiffCounts": _count(f for r in rows for f in r["diffFields"]),
            "matchedRows": len(matched), "unmatchedRows": len(rows) - len(matched),
            "inferenceSettingsDistinct": len(request_settings),
            "temperature_maxTokens": sorted({(t, m) for t, m, _ in request_settings}),
            "responseSchemaShaSameAsDirect": (direct_metrics.get("generation") or {}).get("responseSchemaSha256")
            == (agent_metrics.get("generation") or {}).get("responseSchemaSha256"),
            "metricsDirect": {name: _subset_metrics([direct[i] for i in ids]) for name, ids in sets.items()},
            "metricsAgent": {name: _subset_metrics([agent[i] for i in ids]) for name, ids in sets.items()},
            "decisionFlips": flips,
            "flipCounts": _count(f"{f['kind']}|{'same-input' if f['sameInput'] else 'input-differs'}" for f in flips)}
    return result


def _count(values) -> dict:
    out: dict = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--agent-dir", type=Path, required=True)
    p.add_argument("--direct-dir", type=Path, required=True)
    p.add_argument("--dataset-dir", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out}가 이미 있습니다 (덮어쓰지 않음)")
    args.out.write_text(json.dumps(analyze(args.agent_dir, args.direct_dir, args.dataset_dir), ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
