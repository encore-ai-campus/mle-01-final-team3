"""복합 광고(위반 코드가 둘 이상)에서 D·E·F 검색이 위반마다 필요한 근거를 찾았는지 채점한다.

검색은 다시 하지 않고 method_compare_20261229의 저장된 순위만 읽는다. 서버·OpenAI를 쓰지 않는다.
  정답 후보표:  uv run python -m scripts.score_compound_evidence gold --out <정답 파일>
  채점:         uv run python -m scripts.score_compound_evidence score --gold <정답 파일> --out <요약 JSON>

D  규칙·LLM 결합 검색(그래프 없음)   E  D + 짝 조항 + 인용 조항 최대 1개(운영 기본)   F  E + 3홉 인용 조항
정답 후보는 위반 코드 → 별표 1의 행(annex1_violation_codes.json) + 법 제8조제1항의 같은 번호 호로 기계적으로 만든다.
순위는 법령 결과만으로 매긴다. 한 위반의 근거를 다 찾았다는 것은 별표 1 행과 법의 호를 모두 찾았다는 뜻이다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.compare_search_methods import DATA, REPS, SETS, mean, percentile, read_rows

ROOT = Path(__file__).resolve().parents[1]
SAVED = DATA / "search_baseline" / "method_compare_20261229"
NEW_EXPRESSION = DATA / "search_new_expression_v2.jsonl"
NEW_EXPRESSION_SAVED = DATA / "search_baseline" / "new_expression_20261229"
CODE_MAP = ROOT / "data" / "agent_contract" / "annex1_violation_codes.json"
ANNEX1, ACT8 = "426e03491e10c123:B001:", "91ecaf0c8f7a4dda:A008:P001:I"
CONDITIONS = ("D", "E", "F")


def evidence_for(code: str, rows: list[dict]) -> list[str]:
    """위반 코드 하나의 필요 근거: 그 코드만 가리키는 별표 1 행 하나 + 법 제8조제1항의 호."""
    annex = [r["chunkId"] for r in rows if r["chunkId"].startswith(ANNEX1) and r["codes"] == [code]]
    if len(annex) != 1:
        raise SystemExit(f"{code}: 별표 1 행이 하나로 정해지지 않습니다 {annex}")
    return [annex[0], f"{ACT8}{int(code.split('-')[0]):03d}"]


def build_gold(out: Path) -> None:
    rows = json.loads(CODE_MAP.read_text(encoding="utf-8"))["rows"]
    lines = []
    for name, path in {**SETS, "newexp": NEW_EXPRESSION}.items():
        for case in read_rows(path):
            extra = case.get("additional_violation_codes") or []
            if not extra:
                continue
            codes = [case["violation_type_code"], *extra]
            evidence = {code: evidence_for(code, rows) for code in codes}
            if set(evidence[codes[0]]) != set(case["answer"]["relevant_chunk_ids"]):
                raise SystemExit(f"{case['case_id']}: 대표 코드 근거가 기존 정답과 다릅니다")
            lines.append({"caseId": case["case_id"], "set": name, "query": case["query"],
                          "productFacts": case.get("product_facts"), "primaryCode": codes[0],
                          "additionalCodes": extra, "evidenceByCode": evidence,
                          "status": "PENDING_USER_REVIEW"})
    with out.open("x", encoding="utf-8", newline="\n") as fh:  # 이미 있으면 덮어쓰지 않는다
        fh.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    print(f"{len(lines)}건 저장: {out}")


def score(ids: list[str], case: dict) -> dict:
    evidence = case["evidenceByCode"]
    gold = {cid for ids_ in evidence.values() for cid in ids_}
    rank = {cid: i for i, cid in enumerate(ids, 1)}
    hit = lambda k: sum(cid in gold for cid in ids[:k])  # noqa: E731
    found = {code: all(cid in rank for cid in need) for code, need in evidence.items()}
    extra = {cid for code in case["additionalCodes"] for cid in evidence[code]}
    primary = set(evidence[case["primaryCode"]])
    return {"count": len(ids), "hits": {"5": hit(5), "10": hit(10), "all": hit(None)},
            "shown": {"5": len(ids[:5]), "10": len(ids[:10]), "all": len(ids)},
            "firstRank": min((rank[c] for c in gold if c in rank), default=None),
            "goldCount": len(gold), "missing": sorted(gold - set(rank)),
            "primaryFound": len(primary & set(rank)), "primaryNeed": len(primary),
            "extraFound": len(extra & set(rank)), "extraNeed": len(extra),
            "primaryAll": found[case["primaryCode"]], "extraAll": all(found[c] for c in case["additionalCodes"]),
            "everyAll": all(found.values()),
            "annexAll": all(need[0] in rank for need in evidence.values())}


def summarize(rows: list[dict]) -> dict:
    """회차별로 합계를 낸 뒤 평균과 최솟값~최댓값을 구한다."""
    def spread(per_rep):
        return {"mean": round(mean(per_rep), 3), "min": round(min(per_rep), 3), "max": round(max(per_rep), 3)}
    reps = sorted({r["rep"] for r in rows})
    by_rep = [[r["score"] for r in rows if r["rep"] == rep] for rep in reps]
    out = {"cases": len(by_rep[0]), "reps": len(reps)}
    for key in ("primaryAll", "extraAll", "everyAll", "annexAll", "primaryFound", "extraFound", "count"):
        out[key] = spread([sum(s[key] for s in one) for one in by_rep])
    out["primaryNeed"], out["extraNeed"] = (sum(s[k] for s in by_rep[0]) for k in ("primaryNeed", "extraNeed"))
    for k in ("5", "10", "all"):  # 반환된 법령 전체 중 정답 근거의 비율
        out[f"precision@{k}"] = spread([sum(s["hits"][k] for s in one) / sum(s["shown"][k] for s in one)
                                        for one in by_rep])
    out["MRR"] = spread([mean([1 / s["firstRank"] if s["firstRank"] else 0 for s in one]) for one in by_rep])
    return out


def run_score(gold_path: Path, out: Path) -> None:
    gold = {c["caseId"]: c for c in read_rows(gold_path)}
    rows, times = [], {k: [] for k in ("D", "E", "F", "E-D", "F-E")}
    for name in SETS:
        for rep in REPS:
            for row in read_rows(SAVED / f"search_{name}_r{rep}.jsonl"):
                if row["caseId"] not in gold:
                    continue
                if row["E"]["legal"][:len(row["D"]["legal"])] != row["D"]["legal"] or \
                        row["F"]["legal"][:len(row["E"]["legal"])] != row["E"]["legal"]:
                    raise SystemExit(f"{row['caseId']}: 앞 조건의 결과 뒤에 덧붙인 형태가 아닙니다")
                for cond in CONDITIONS:
                    rows.append({"set": name, "rep": rep, "cond": cond, "caseId": row["caseId"],
                                 "legal": row[cond]["legal"], "score": score(row[cond]["legal"], gold[row["caseId"]])})
                    times[cond].append(row[cond]["ms"])
                times["E-D"].append(row["E"]["ms"] - row["D"]["ms"])
                times["F-E"].append(row["F"]["hopMs"])
    # 새 표현 7건은 E(하이브리드)만 저장돼 있다. D와 F는 재지 않았다
    for rep in REPS:
        for row in read_rows(NEW_EXPRESSION_SAVED / f"ablation_newexpLlm{rep}.jsonl"):
            if row["caseId"] in gold:
                ids = row["hybrid"]["legal"]
                rows.append({"set": "newexp", "rep": rep, "cond": "E", "caseId": row["caseId"], "legal": ids,
                             "score": score(ids, gold[row["caseId"]])})
    pick = lambda sets, cond: [r for r in rows if r["set"] in sets and r["cond"] == cond]  # noqa: E731
    groups = {"main14": ("ad78", "new51"), "ad78": ("ad78",), "new51": ("new51",)}
    summary = {"goldStatus": sorted({c["status"] for c in gold.values()}),
               "summary": {g: {c: summarize(pick(s, c)) for c in CONDITIONS} for g, s in groups.items()},
               "newexpE": summarize(pick(("newexp",), "E")),
               "timeMs": {k: {"n": len(v), "mean": round(mean(v), 1), "p50": round(percentile(v, .5), 1),
                              "p95": round(percentile(v, .95), 1)} for k, v in times.items()},
               "rows": rows}
    changes = {}
    for before, after in (("D", "E"), ("E", "F")):
        for key in ("primaryAll", "extraAll", "everyAll"):
            avg = {c: {i: mean([r["score"][key] for r in pick(groups["main14"], c) if r["caseId"] == i])
                       for i in {r["caseId"] for r in pick(groups["main14"], c)}} for c in (before, after)}
            changes[f"{before}->{after} {key}"] = {
                "better": sorted(i for i in avg[after] if avg[after][i] > avg[before][i]),
                "worse": sorted(i for i in avg[after] if avg[after][i] < avg[before][i])}
    summary["changes"] = changes
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, ensure_ascii=False, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("gold", "score"))
    parser.add_argument("--gold", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build_gold(args.out) if args.step == "gold" else run_score(args.gold, args.out)


if __name__ == "__main__":
    main()
