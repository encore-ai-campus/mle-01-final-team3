"""심의 trajectory 평가: 단계별 성공률과 단계마다 고른 것(도구 선택)이 평가셋 정답과 맞는지 잰다.

입력은 measure_review_latency.py가 남긴 JSONL(건마다 caseId·runId)이다.
진행 기록은 API(GET /review-runs/{runId}/events)로 가져오므로 DB에 직접 붙지 않는다.
평가셋 정답: data/data_evaluation/광고문구_검색골든셋_v1.jsonl (위반 코드, 정답 근거 조항)

재는 것
1. step 성공률: 접수 → 검색어 확장 → 후보 검색 → 근거 확정 → 판정 시작 → 판정 완료, 단계마다 도달한 비율
2. 단계별 선택이 정답과 맞는 비율 (평가셋 문구만, 12/16 참고 문구는 뺀다)
   - 검색어 확장: LLM이 고른 의심 위반 코드(rule "llm:코드")에 정답 위반 코드가 있나 (위반 문구, LLM을 부른 건만)
   - 근거 확정: 판정에 넘긴 근거에 정답 근거 조항이 하나라도 있나 (위반 문구)
   - 판정 인용: 판정이 인용한 근거에 정답 근거 조항이 있나 (위반 문구)
   - 판정: 적합·부적합이 정답과 같은가 (전체), 위반 코드가 정답과 같은가 (위반 문구를 부적합으로 맞힌 건)

예)
  python3 scripts/evaluate_trajectory.py kpi_results/review_..._aws-trajectory.jsonl \
      --base https://cosafy.vercel.app/api/v1 --email 마케팅계정

비밀번호는 실행하면 묻는다(화면에 안 보임). 환경변수 COSAFY_PASSWORD 로 줘도 된다.
결과는 입력 파일 옆에 .trajectory.json(건별·요약)으로 저장한다.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_review_latency import Api  # noqa: E402  같은 로그인·요청 방식을 쓴다

GOLDEN = Path(__file__).resolve().parents[1] / "data" / "data_evaluation" / "광고문구_검색골든셋_v1.jsonl"
STEPS = [("ACCEPTED", "심의 작업 접수"), ("QUERY_EXPANDED", "검색어 확장"), ("CANDIDATES_FOUND", "후보 근거 검색"),
         ("EVIDENCE_SELECTED", "근거 확정"), ("JUDGING", "판정 시작"), ("JUDGED", "판정 완료")]


def chunk(value: str | None) -> str:
    """'law:abc:A008' 같은 근거 번호에서 앞의 종류 표시를 뗀다."""
    text = str(value or "")
    return text.split(":", 1)[1] if text.split(":", 1)[0] in {"law", "case", "fact"} else text


def load_golden() -> dict[str, dict]:
    cases = {}
    for line in GOLDEN.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            cases[row["case_id"]] = row
    return cases


def evaluate_run(events: list[dict], gold: dict | None) -> dict:
    by_step: dict[str, list[dict]] = {}
    for event in events:
        by_step.setdefault(event["step"], []).append(event)
    judged = next((e for e in by_step.get("JUDGED", []) if e.get("status") == "DONE"), None)
    reached = {step: bool(by_step.get(step)) and (step != "JUDGED" or judged is not None) for step, _ in STEPS}

    queries = [q for e in by_step.get("QUERY_EXPANDED", []) for q in (e.get("data") or {}).get("queries") or []]
    llm_codes = sorted({str(q.get("rule"))[4:] for q in queries if str(q.get("rule", "")).startswith("llm:")})
    selected = {chunk(s.get("chunkId")) for e in by_step.get("EVIDENCE_SELECTED", [])
                for s in (e.get("data") or {}).get("selected") or []}
    data = (judged or {}).get("data") or {}
    cited = {chunk(c) for c in data.get("citedIds") or []}
    row = {"reached": reached, "llmCodes": llm_codes, "selectedCount": len(selected), "citedCount": len(cited),
           "decision": data.get("decision"), "violationCode": data.get("violationCode")}
    if gold is None:
        return row

    violation = bool(gold["is_violation"])
    codes = {c for c in [gold.get("violation_type_code"), *(gold.get("additional_violation_codes") or [])] if c}
    relevant = {chunk(c) for c in (gold.get("answer") or {}).get("relevant_chunk_ids") or []}
    row["gold"] = {"violation": violation, "codes": sorted(codes), "relevantCount": len(relevant)}
    if judged is not None:
        row["decisionCorrect"] = (data.get("decision") == "UNSUITABLE") == violation
    if violation:
        if llm_codes:
            row["llmCodeHit"] = bool(codes & set(llm_codes))
        if relevant and by_step.get("EVIDENCE_SELECTED"):
            row["selectedHit"] = bool(relevant & selected)
        if relevant and judged is not None:
            row["citedHit"] = bool(relevant & cited)
        if judged is not None and data.get("decision") == "UNSUITABLE":
            row["codeCorrect"] = str(data.get("violationCode")) in codes
    return row


def rate(rows: list[dict], key: str) -> dict:
    values = [r[key] for r in rows if key in r]
    return {"hit": sum(values), "total": len(values),
            "rate": round(sum(values) / len(values), 3) if values else None}


def summarize(rows: list[dict]) -> dict:
    total = len(rows)
    steps = []
    for step, label in STEPS:
        count = sum(r["reached"][step] for r in rows)
        steps.append({"step": step, "label": label, "reached": count, "total": total,
                      "rate": round(count / total, 3) if total else None})
    golden = [r for r in rows if "gold" in r]
    violations = [r for r in golden if r["gold"]["violation"]]
    return {
        "runs": total,
        "steps": steps,
        "goldenCases": len(golden),
        "violationCases": len(violations),
        "llmCalledOnViolation": sum(bool(r["llmCodes"]) for r in violations),
        "selection": {
            "queryLlmCode": rate(golden, "llmCodeHit"),
            "evidenceSelected": rate(golden, "selectedHit"),
            "judgeCited": rate(golden, "citedHit"),
            "decision": rate(golden, "decisionCorrect"),
            "violationCode": rate(golden, "codeCorrect"),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("records", help="measure_review_latency.py 결과 JSONL")
    ap.add_argument("--base", required=True, help="API 주소, 예: https://cosafy.vercel.app/api/v1")
    ap.add_argument("--email", required=True, help="마케팅 담당자 계정")
    ap.add_argument("--include-warmup", action="store_true", help="첫 심의 1건도 넣음 (기본은 뺌)")
    args = ap.parse_args()

    records = [json.loads(line) for line in Path(args.records).read_text(encoding="utf-8").splitlines() if line.strip()]
    records = [r for r in records if r.get("runId") and (args.include_warmup or not r.get("warmup"))]
    golden = load_golden()

    api = Api(args.base)
    password = os.environ.get("COSAFY_PASSWORD") or getpass.getpass("비밀번호: ")
    api.call("/auth/login", "POST", {"email": args.email, "password": password, "loginType": "STAFF"})

    rows = []
    for record in records:
        events = api.call(f"/review-runs/{record['runId']}/events").get("items") or []
        row = evaluate_run(events, golden.get(record.get("caseId")))
        rows.append({"caseId": record.get("caseId"), "runId": record["runId"], "status": record.get("status"), **row})

    summary = summarize(rows)
    out = Path(args.records).with_suffix(".trajectory.json")
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"심의 {summary['runs']}건 (평가셋 {summary['goldenCases']}건, 그중 위반 {summary['violationCases']}건)")
    print("\n[단계별 성공률]")
    for s in summary["steps"]:
        print(f"  {s['label']}: {s['reached']}/{s['total']}")
    print("\n[단계별 선택이 정답과 맞는 비율]")
    labels = {"queryLlmCode": "검색어 확장 (LLM 의심 코드에 정답 코드)", "evidenceSelected": "근거 확정 (정답 조항 포함)",
              "judgeCited": "판정 인용 (정답 조항 인용)", "decision": "판정 (적합·부적합)", "violationCode": "판정 (위반 코드)"}
    for key, label in labels.items():
        r = summary["selection"][key]
        print(f"  {label}: {r['hit']}/{r['total']}")
    print(f"  (위반 문구 중 LLM 의심 코드를 고른 건: {summary['llmCalledOnViolation']}/{summary['violationCases']})")
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
