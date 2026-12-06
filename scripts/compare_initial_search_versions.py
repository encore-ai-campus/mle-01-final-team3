"""두 최초 검색 스냅샷(기준·후보)의 필수 근거 도달을 비교한다 (정답은 채점에만 사용).

  uv run python -m scripts.compare_initial_search_versions \
      --base data/data_evaluation/search_baseline/cp07_search126/initial_search/initial_search.jsonl \
      --candidate data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v9/initial_search.jsonl \
      --answer data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl \
      --out data/data_evaluation/search_baseline/cp07_search126/compare_guarded_v9.json

정답 파일: 검색셋 reference.required_evidence_ids 또는 판정셋 evidenceIds. 구간(split)별·근거 종류별로
행 단위(필수 근거 전부)·근거 단위 도달, 기준 대비 얻은/잃은 근거, 행당 법령 결과 수, 예외 행(별표 1 R013) 유지를 낸다.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.summarize_search_stage_loss import kind
from src.retrieval.bm25_retriever import file_sha256
from src.retrieval.search_snapshot import read_jsonl

EXCEPTION_ROW = "426e03491e10c123:B001:R013"


def load_answers(paths: list[Path]) -> dict[str, list[str]]:
    answers = {}
    for path in paths:
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            ref = row.get("reference")
            answers[row["id"]] = (ref or {}).get("required_evidence_ids") if ref else (row.get("evidenceIds") or [])
    return answers


def legal_ids(snap: dict) -> list[str]:
    return [r["chunkId"] for r in snap["response"]["results"] if r["evidenceType"] == "LEGAL_PROVISION"]


def score(snaps: dict[str, dict], answers: dict[str, list[str]], ids: list[str]) -> dict:
    rows = [(i, legal_ids(snaps[i]), answers[i]) for i in ids]
    found = lambda law, g: g.split(":", 1)[1] in law
    req = [(law, g) for _, law, gold in rows for g in gold]
    by_kind_found = Counter(kind(g) for law, g in req if found(law, g))
    by_kind_total = Counter(kind(g) for _, g in req)
    with_gold = [(law, gold) for _, law, gold in rows if gold]
    return {
        "rows": len(rows),
        "rowsAllRequiredFound": f"{sum(all(found(law, g) for g in gold) for law, gold in with_gold)}/{len(with_gold)}",
        "requiredEvidence": f"{sum(found(law, g) for law, g in req)}/{len(req)}",
        "byKind": {k: f"{by_kind_found[k]}/{n}" for k, n in sorted(by_kind_total.items())},
        "meanLegalResults": round(sum(len(law) for _, law, _ in rows) / len(rows), 3) if rows else None,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", type=Path, required=True)
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--answer", type=Path, nargs="+", required=True)
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    base = {s["sampleId"]: s for s in read_jsonl(a.base)}
    cand = {s["sampleId"]: s for s in read_jsonl(a.candidate)}
    if set(base) != set(cand):
        raise SystemExit("두 스냅샷의 표본이 다릅니다")
    for s in (*base.values(), *cand.values()):
        if s["response"]["indexVersion"] != next(iter(base.values()))["response"]["indexVersion"]:
            raise SystemExit("색인 버전이 다른 표본이 있습니다")
    answers = load_answers(a.answer)
    splits = sorted({s.get("split") or "all" for s in base.values()})
    report = {"artifact": "initial_search_version_comparison", "note": "정답은 채점에만 사용. AI_VERIFIED 정답은 proxy.",
              "base": {"path": str(a.base), "sha256": file_sha256(a.base)},
              "candidate": {"path": str(a.candidate), "sha256": file_sha256(a.candidate)},
              "answer": [{"path": str(x), "sha256": file_sha256(x)} for x in a.answer], "bySplit": {}}
    for split in [*splits, "ALL"] if len(splits) > 1 else splits:
        ids = sorted(i for i, s in base.items() if split == "ALL" or (s.get("split") or "all") == split)
        gained, lost, delta = [], [], Counter()
        for i in ids:
            b, c = legal_ids(base[i]), legal_ids(cand[i])
            delta[len(c) - len(b)] += 1
            for g in answers[i]:
                cid = g.split(":", 1)[1]
                if cid in c and cid not in b:
                    gained.append([i, g])
                if cid in b and cid not in c:
                    lost.append([i, g])
        had_exception = [i for i in ids if EXCEPTION_ROW in legal_ids(base[i])]
        report["bySplit"][split] = {
            "base": score(base, answers, ids), "candidate": score(cand, answers, ids),
            "gained": gained, "lost": lost,
            "legalResultCountDelta": {str(k): v for k, v in sorted(delta.items())},
            "exceptionRowKept": f"{sum(EXCEPTION_ROW in legal_ids(cand[i]) for i in had_exception)}/{len(had_exception)}",
        }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
