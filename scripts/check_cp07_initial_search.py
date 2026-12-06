"""CP07 판정 검증 64건 최초 검색 스냅샷 점검 (수집 품질 + 정답 근거 도달 진단).

모델 입력에는 아무것도 넣지 않는다. answer_key의 evidenceIds·decision은 점검표 집계에만 쓴다.

  uv run python -m scripts.check_cp07_initial_search \
      --run-dir data/data_evaluation/cot_react/judge_cp07_val64 \
      --answer-dir data/data_evaluation/cp07_final/tasks/CP07_team_judge_synthetic_validation_AI_VERIFIED/answer_key

출력: <run-dir>/initial_search_check.json, <run-dir>/initial_search_per_sample.csv
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from scripts.cp07_evidence_gap_rules import fixed_results, gap_rules

ANSWERS = {"approved_baseline": "judge_baseline_validation.jsonl", "ai_verified": "judge_ai_validation.jsonl"}
RULES = ("R3a", "R3b", "R3c", "R3d")
PROBES = {  # diagnostics/ 안의 보완 검색 진단 파일 (있으면 집계)
    "depth_k10": "retry_probe_legal_k10.jsonl",
    "depth_k20": "retry_probe_legal_k20.jsonl",
    "k10_ctx_top_judgment_quote": "retry_probe_legal_k10_ctx-top_judgment_quote.jsonl",
    "k10_ctx_referenced_provisions": "retry_probe_legal_k10_ctx-referenced_provisions.jsonl",
    "annex_items": "retry_probe_annex_items.jsonl",  # R3b 머리행의 목 행 구조 조회 (R3b 발동 표본만)
}


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence_id(result: dict) -> str:
    """search_from_retrieval과 같은 규칙: 법령·사례는 law:{chunkId}, 제품 사실은 fact:{chunkId}."""
    prefix = "fact" if result["evidenceType"] == "PRODUCT_FACT" else "law"
    return f"{prefix}:{result['chunkId']}"


def ratio(num: int, den: int) -> dict:
    return {"num": num, "den": den, "rate": round(num / den, 4) if den else None}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--answer-dir", type=Path, required=True)
    a = p.parse_args(argv)

    inputs = {r["id"]: r for r in read_jsonl(a.run_dir / "inputs" / "judge_search_input.jsonl")}
    snap_path = a.run_dir / "initial_search" / "initial_search.jsonl"
    snaps = read_jsonl(snap_path)
    answers, answer_files = {}, {}
    for name, fname in ANSWERS.items():
        path = a.answer_dir / fname
        answer_files[name] = {"file": fname, "sha256": sha256(path)}
        answers.update({r["id"]: r for r in read_jsonl(path)})

    rows = []
    for s in snaps:
        sid, resp = s["sampleId"], s["response"]
        ans, meta = answers[sid], inputs[sid]
        results = resp["results"]
        legal = [r for r in results if r["evidenceType"] == "LEGAL_PROVISION"]
        located = [r for r in legal if (r.get("citation") or "").strip()]
        ranked_ids = [evidence_id(r) for r in results]
        gold = list(dict.fromkeys(ans.get("evidenceIds") or []))
        reached = [g for g in gold if g in ranked_ids]
        legal_status = resp["targetStatuses"].get("LEGAL_PROVISION", {}).get("status")
        rows.append({
            "id": sid, "cp07Set": meta["cp07Set"], "decision": ans["decision"], "violationCode": ans.get("violationCode"),
            "status": resp["status"],
            "targets": {t: f"{v['status']}:{v['count']}" for t, v in resp["targetStatuses"].items()},
            "resultCount": len(results), "legalCount": len(legal), "locatedLegalCount": len(located),
            "graph": s["trace"]["graph"]["status"], "graphAdded": len(s["trace"]["graph"].get("added") or []),
            "repeatIdentical": s["repeatIdentical"], "elapsedMs": s["elapsedMs"],
            "goldEvidenceIds": gold, "goldReached": reached,
            "goldAny": bool(reached) if gold else None, "goldAll": (len(reached) == len(gold)) if gold else None,
            "firstGoldRank": min((ranked_ids.index(g) + 1 for g in reached), default=None),
            # 실험 계약 §3 근거 부족 분기 v1 규칙 1(법령 NO_MATCH 또는 조항 위치 있는 법령 후보 없음)
            "retryRule1": legal_status == "NO_MATCH" or not located,
            "responseSha256": s["responseSha256"],
        })
        # 규칙 3 후보: 검색 응답 필드만으로 판별 (정답 미사용, scripts/cp07_evidence_gap_rules.py)
        gaps = gap_rules(fixed_results(resp, meta))
        for rule in RULES:
            rows[-1][f"retry{rule}"] = gaps[rule]["fire"]
        rows[-1]["gapDetail"] = {k: {kk: vv for kk, vv in v.items() if kk not in ("fire", "target")}
                                 for k, v in gaps.items() if k in RULES}

    def summarize(sel: list[dict]) -> dict:
        with_gold = [r for r in sel if r["goldEvidenceIds"]]
        unsuit = [r for r in with_gold if r["decision"] == "UNSUITABLE"]
        elapsed = sorted(r["elapsedMs"] for r in sel)
        return {
            "rows": len(sel),
            "statusFound": ratio(sum(r["status"] == "FOUND" for r in sel), len(sel)),
            "repeatIdentical": ratio(sum(r["repeatIdentical"] is True for r in sel), len(sel)),
            "graphUsed": ratio(sum(r["graph"] == "USED" for r in sel), len(sel)),
            "retryRule1Triggered": ratio(sum(r["retryRule1"] for r in sel), len(sel)),
            "goldAnyReached": ratio(sum(bool(r["goldAny"]) for r in with_gold), len(with_gold)),
            "goldAllReached": ratio(sum(bool(r["goldAll"]) for r in with_gold), len(with_gold)),
            "goldAnyReachedUnsuitable": ratio(sum(bool(r["goldAny"]) for r in unsuit), len(unsuit)),
            "goldAllReachedUnsuitable": ratio(sum(bool(r["goldAll"]) for r in unsuit), len(unsuit)),
            "elapsedMs": {"p50": elapsed[len(elapsed) // 2], "max": elapsed[-1]} if elapsed else None,
        }

    # 보완 검색 진단: 병합 후 정답 근거가 새로 들어왔는지 (모든 표본에 1회 보완 검색한 진단 파일 기준)
    from src.retrieval.search_snapshot import merge_supplementary

    by_id = {s["sampleId"]: s for s in snaps}
    probes = {}
    for name, fname in PROBES.items():
        path = a.run_dir / "diagnostics" / fname
        if not path.exists():
            continue
        for rec in read_jsonl(path):
            init = by_id[rec["sampleId"]]["response"]
            merged = merge_supplementary(init, rec["response"])
            probes.setdefault(name, {})[rec["sampleId"]] = {
                "ids": {evidence_id(r) for r in merged["results"]},
                "added": len(merged["results"]) - len(init["results"])}
    for r in rows:
        for name, got in probes.items():
            p = got.get(r["id"])
            r[f"probe_{name}_added"] = None if p is None else p["added"]
            r[f"probe_{name}_goldAll"] = (None if p is None or not r["goldEvidenceIds"]
                                          else all(g in p["ids"] for g in r["goldEvidenceIds"]))
            r[f"probe_{name}_gainedGold"] = (None if p is None else
                                             [g for g in r["goldEvidenceIds"] if g in p["ids"] and g not in r["goldReached"]])

    def rule_table(sel: list[dict]) -> dict:
        gold_rows = [r for r in sel if r["goldEvidenceIds"]]
        missed = [r for r in gold_rows if not r["goldAll"]]
        out = {}
        for rule in (*RULES, "R3_any"):
            fire = (lambda r: any(r[f"retry{x}"] for x in RULES)) if rule == "R3_any" else (lambda r, k=rule: r[f"retry{k}"])
            fired = [r for r in sel if fire(r)]
            fired_gold = [r for r in fired if r["goldEvidenceIds"]]
            entry = {
                "fired": ratio(len(fired), len(sel)),
                "missedAmongFired": ratio(sum(not r["goldAll"] for r in fired_gold), len(fired_gold)),
                "firedAmongMissed": ratio(sum(fire(r) for r in missed), len(missed)),
                "recoveredByProbe": {},
            }
            for name in probes:
                done = [r for r in fired_gold if not r["goldAll"] and r[f"probe_{name}_goldAll"] is not None]
                entry["recoveredByProbe"][name] = {
                    "rowsNowAllGold": ratio(sum(bool(r[f"probe_{name}_goldAll"]) for r in done), len(done)),
                    "rowsGainedAnyGold": ratio(sum(bool(r[f"probe_{name}_gainedGold"]) for r in done), len(done)),
                    "meanAddedCandidates": round(sum(r[f"probe_{name}_added"] for r in fired
                                                     if r[f"probe_{name}_added"] is not None)
                                                 / max(1, sum(r[f"probe_{name}_added"] is not None for r in fired)), 1),
                }
            out[rule] = entry
        out["_baseline"] = {"rowsWithGold": len(gold_rows), "missedRows": len(missed)}
        return out

    report = {
        "artifact": "cp07_judge_val64_initial_search_check",
        "scope": "수집 품질과 정답 근거 도달 진단. 판정 정확도가 아님. AI_VERIFIED 정답은 proxy.",
        "inputs": {"initial_search.jsonl": sha256(snap_path), "answerKeys": answer_files},
        "overall": summarize(rows),
        "bySet": {k: summarize([r for r in rows if r["cp07Set"] == k]) for k in ANSWERS},
        "gapRules": {
            "note": ("규칙 발동은 검색 응답 필드만으로 계산. missedAmongFired·firedAmongMissed·recoveredByProbe는 "
                     "정답을 쓰는 사후 진단이며 규칙 조건에 넣지 않는다."),
            "probesFound": sorted(probes),
            "overall": rule_table(rows),
            "bySet": {k: rule_table([r for r in rows if r["cp07Set"] == k]) for k in ANSWERS},
        },
        "missedGold": [{"id": r["id"], "cp07Set": r["cp07Set"], "decision": r["decision"],
                        "missing": [g for g in r["goldEvidenceIds"] if g not in r["goldReached"]]}
                       for r in rows if r["goldEvidenceIds"] and not r["goldAll"]],
    }
    (a.run_dir / "initial_search_check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                                        encoding="utf-8")
    cols = ["id", "cp07Set", "decision", "violationCode", "status", "targets", "resultCount", "legalCount",
            "locatedLegalCount", "graph", "graphAdded", "repeatIdentical", "elapsedMs", "goldEvidenceIds",
            "goldReached", "goldAny", "goldAll", "firstGoldRank", "retryRule1",
            *[f"retry{x}" for x in RULES], "gapDetail",
            *[f"probe_{n}_{m}" for n in probes for m in ("added", "goldAll", "gainedGold")], "responseSha256"]
    with (a.run_dir / "initial_search_per_sample.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
                        for k, v in r.items()})
    print(json.dumps({k: report[k] for k in ("overall", "bySet", "gapRules")}, ensure_ascii=False, indent=2))
    print("missedGold rows:", len(report["missedGold"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
