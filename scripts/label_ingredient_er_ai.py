"""블라인드 원료 검토 사례의 AI 초안을 만든다. --execute 없이는 API를 호출하지 않는다.

외부 요청에는 제품명·제품/원료/청크 내부 ID를 넣지 않는다. 원료 원문 이름과
마스터 원천의 대표명·이명·인정번호만 전송하고 후보 ID는 로컬에서 복원한다.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path


SYSTEM = (
    "You are reviewing whether a product ingredient mention is the SAME specific standardized ingredient "
    "as one candidate, using only the shown public source names, aliases, and recognition numbers. "
    "Do not see or infer any prior resolver prediction. The candidate list is not exhaustive. "
    "Return JSON object with answers array in exactly the same order as the input cases. "
    "Each answer has decision MATCH/NO_MATCH/UNRESOLVED, "
    "candidate_token C1..C8 for MATCH or null otherwise, short Korean reason citing source names/number, "
    "confidence high/medium/low. "
    "MATCH only if exactly one candidate is justified. Use UNRESOLVED for competing candidates, "
    "unclear identity, or insufficient search evidence. NO_MATCH means none of the shown candidates match "
    "after comparing the source forms; this is a provisional decision, not proof the full master lacks a match."
)


def payload_case(case: dict) -> dict:
    return {"raw_name": case["raw_name"],
            "candidates": [
                {"token": f"C{i}", "name": candidate["name"],
                 "recognition_no": candidate.get("recognition_no"),
                 "source_names": candidate.get("source_names", {})}
                for i, candidate in enumerate(case["candidate_masters"], 1)]}


def apply_answer(case: dict, answer: dict) -> dict:
    decision = answer.get("decision")
    if decision not in {"MATCH", "NO_MATCH", "UNRESOLVED"}:
        raise ValueError(f"invalid decision for {case['case_id']}: {decision!r}")
    reason = answer.get("reason")
    confidence = answer.get("confidence")
    if not isinstance(reason, str) or not reason.strip() or confidence not in {"high", "medium", "low"}:
        raise ValueError(f"missing reason/confidence for {case['case_id']}")
    candidate = None
    if decision == "MATCH":
        token = answer.get("candidate_token", answer.get("candidate"))
        if not isinstance(token, str) or not token.startswith("C") or not token[1:].isdigit():
            raise ValueError(f"invalid candidate token for {case['case_id']}: {token!r}")
        position = int(token[1:]) - 1
        if not 0 <= position < len(case["candidate_masters"]):
            raise ValueError(f"unknown candidate token for {case['case_id']}: {token!r}")
        candidate = case["candidate_masters"][position]
    return {"decision": decision, "master_id": candidate["ingredient_id"] if candidate else None,
            "reason": reason.strip(),
            "evidence_chunk_ids": [case["product_chunk_id"], candidate["source_chunk_id"]]
            if candidate else [case["product_chunk_id"]],
            "confidence": confidence}


def _save_progress(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def run(cases: list[dict], progress: Path, *, model: str, batch_size: int = 5) -> dict:
    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv()
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    done = json.loads(progress.read_text(encoding="utf-8")) if progress.exists() else {}
    def ask(batch: list[dict]) -> list[dict]:
        payload = {"cases": [payload_case(case) for case in batch]}
        response = client.chat.completions.create(
            model=model, temperature=0, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": SYSTEM},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
        return json.loads(response.choices[0].message.content)["answers"]

    for start in range(0, len(cases), batch_size):
        batch = [case for case in cases[start:start + batch_size] if case["case_id"] not in done]
        if not batch:
            continue
        answers = ask(batch)
        if len(answers) != len(batch):
            answers = [ask([case])[0] for case in batch]
        for case, answer in zip(batch, answers):
            try:
                done[case["case_id"]] = apply_answer(case, answer)
            except ValueError:
                done[case["case_id"]] = apply_answer(case, ask([case])[0])
        _save_progress(progress, done)
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--progress", type=Path, required=True)
    parser.add_argument("--model", default=None)
    parser.add_argument("--execute", action="store_true", help="공개 원료명·마스터 표기를 외부 AI API에 전송")
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.review.read_text(encoding="utf-8").splitlines()]
    if not args.execute:
        print(json.dumps({"mode": "dry-run", "cases": len(cases),
                          "external_fields": list(payload_case(cases[0])) if cases else []}, ensure_ascii=False))
        return
    model = args.model or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"
    decisions = run(cases, args.progress, model=model)
    if len(decisions) != len(cases):
        raise ValueError("incomplete AI decisions")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for case in cases:
            case["ai_draft"] = {**decisions[case["case_id"]], "model": model,
                                "drafted_at": datetime.now(timezone.utc).isoformat()}
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")
    print(json.dumps({"mode": "completed", "cases": len(cases), "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
