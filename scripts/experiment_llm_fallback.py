"""규칙 + LLM 의심 조항(guarded_v17_llm) 실험: 규칙에 없는 새 표현을 LLM이 메우는지 잰다.

단계
  build    CP12 후보(dev r6 + train r8)에서 검색 입력·정답 파일을 만든다.
  rewrite  같은 판정(위반 유형 또는 적합)을 유지한 채 표현만 바꾼 문구를 LLM으로 만든다(새 표현 세트).
  score    v17 결과와 v17_llm 결과를 같은 정답으로 비교한다.

  python -m scripts.experiment_llm_fallback build --dev <cp12_dev_r6.jsonl> --train <cp12_train_r8.jsonl> --out-dir D
  python -m scripts.experiment_llm_fallback rewrite --out-dir D
  python -m scripts.capture_initial_search --input D/<세트>_input.jsonl --legal-strategy guarded_v17 --out-dir D/<세트>_v17
  python -m scripts.capture_initial_search --input D/<세트>_input.jsonl --legal-strategy guarded_v17_llm --out-dir D/<세트>_v17_llm
  python -m scripts.experiment_llm_fallback score --answer D/<세트>_answer.jsonl --base D/<세트>_v17/initial_search.jsonl \
      --candidate D/<세트>_v17_llm/initial_search.jsonl --out D/<세트>_score.json

채점 (법령 결과 LEGAL_PROVISION만)
  - 부적합: 정답 법령 근거(evidenceIds의 law:)가 결과에 모두 있는가, 정답 위반 코드를 가진 행이 결과에 있는가.
  - 적합: v17 결과에 없던 위반 코드 행이 새로 들어왔는가(판정 모델 오탐 위험의 대리 지표), LLM이 의심 목을 냈는가.
  - LLM 호출 여부는 검색 기록의 가설 이름('llm:')으로 센다.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path

from dotenv import load_dotenv

from src.retrieval.bm25_retriever import ROOT
from src.supervisor.violation_codes import load_annex1_codes

REWRITE_MODEL = "gpt-4.1"
REWRITE_PROMPT = "rewrite-v1"
REWRITE_SYSTEM = (
    "너는 식품 광고 문구를 고쳐 쓰는 작가다. 주어진 광고 문구와 같은 뜻·같은 법적 판단을 유지하면서, "
    "원문에 쓰인 핵심 낱말(질병명·약 이름·효능 낱말·비교 낱말·외국어 등)을 그대로 쓰지 말고 "
    "다른 말로 돌려 말하거나 풀어 쓴 한국어 광고 문구 한 개를 써라. 제품 종류와 원재료는 유지한다. "
    "부적합 문구는 같은 위반 유형으로 읽혀야 하고, 적합 문구는 여전히 적합해야 한다. 새 주장을 더하지 마라."
)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def _codes(row: dict) -> list[str]:
    return [c for c in [row.get("violationCode"), *(row.get("additionalViolationCodes") or [])] if c]


def build(args) -> int:
    rows = read_jsonl(args.dev) + (read_jsonl(args.train) if args.train else [])
    inputs, answers = [], []
    for row in rows:
        inputs.append({"id": row["id"], "text": row["text"], "productCategory": row["productCategory"],
                       "recognitionNo": row.get("recognitionNo"), "asOfDate": row["asOfDate"]})
        answers.append({"id": row["id"], "decision": row["decision"], "codes": _codes(row),
                        "lawIds": [e[4:] for e in row.get("evidenceIds") or [] if e.startswith("law:")],
                        "rationale": row.get("rationale"), "text": row["text"]})
    write_jsonl(args.out_dir / f"{args.name}_input.jsonl", inputs)
    write_jsonl(args.out_dir / f"{args.name}_answer.jsonl", answers)
    print(f"{args.name} {len(rows)}행: {Counter(a['decision'] for a in answers)}")
    return 0


def _rewrite_one(client, answer: dict, category: str) -> str:
    label = (f"부적합(위반 유형 {', '.join(answer['codes'])})" if answer["decision"] == "UNSUITABLE" else "적합")
    user = (f"제품 구분: {category}\n판단: {label}\n판단 이유: {(answer.get('rationale') or '')[:400]}\n"
            f"원문: {answer['text']}\n\n"
            'JSON으로만 답해라: {"rewrite": "고쳐 쓴 문구"}')
    response = client.chat.completions.create(
        model=REWRITE_MODEL, temperature=0.7, seed=11, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": REWRITE_SYSTEM}, {"role": "user", "content": user}])
    return json.loads(response.choices[0].message.content or "{}").get("rewrite", "").strip()


def rewrite(args) -> int:
    import openai
    load_dotenv(ROOT / ".env")
    client = openai.OpenAI()
    inputs = {row["id"]: row for row in read_jsonl(args.out_dir / "cp12_input.jsonl")}
    answers = read_jsonl(args.out_dir / "cp12_answer.jsonl")
    with ThreadPoolExecutor(8) as pool:
        texts = list(pool.map(lambda a: _rewrite_one(client, a, inputs[a["id"]]["productCategory"]), answers))
    new_inputs, new_answers = [], []
    for answer, text in zip(answers, texts):
        if not text:
            continue
        rid = f"{answer['id']}-RW"
        new_inputs.append({**inputs[answer["id"]], "id": rid, "text": text})
        new_answers.append({**answer, "id": rid, "text": text, "originalText": answer["text"],
                            "rewriteModel": REWRITE_MODEL, "rewritePrompt": REWRITE_PROMPT})
    write_jsonl(args.out_dir / "rewrite_input.jsonl", new_inputs)
    write_jsonl(args.out_dir / "rewrite_answer.jsonl", new_answers)
    print(f"rewrite {len(new_inputs)}/{len(answers)}행")
    return 0


def _legal(snap: dict) -> list[str]:
    return [r["chunkId"] for r in snap["response"]["results"] if r["evidenceType"] == "LEGAL_PROVISION"]


def _llm_rules(snap: dict) -> list[str]:
    queries = (snap.get("trace", {}).get("queries", {}).get("LEGAL_PROVISION", {}) or {}).get("derivedQueries", [])
    return list(dict.fromkeys(q["rule"].split("#")[0] for q in queries if q["rule"].startswith("llm:")))


def _llm_exceptions(snap: dict) -> list[str]:
    queries = (snap.get("trace", {}).get("queries", {}).get("LEGAL_PROVISION", {}) or {}).get("derivedQueries", [])
    return [q["rule"][5:] for q in queries if q["rule"].startswith("llmx:")]


def _narrow_fired(snap: dict) -> bool:
    """규칙이 '잡았다'고 보는가: 숫자 가설(factual_content) 말고 좁은 가설이 켜졌는가(이때는 LLM을 부르지 않는다)."""
    from src.retrieval.legal_llm_fallback import llm_called
    from src.retrieval.legal_recall_v17 import NARROW_RULES
    queries = (snap.get("trace", {}).get("queries", {}).get("LEGAL_PROVISION", {}) or {}).get("derivedQueries", [])
    rules = {q["rule"] for q in queries}
    return not llm_called(rules, NARROW_RULES | {"recognized_disease_claim"})


def score(args) -> int:
    codes_of = load_annex1_codes()
    answers = {a["id"]: a for a in read_jsonl(args.answer)}
    base = {s["sampleId"]: s for s in read_jsonl(args.base)}
    cand = {s["sampleId"]: s for s in read_jsonl(args.candidate)}
    ids = [i for i in answers if i in base and i in cand]
    rows, summary = [], Counter()

    def coded(chunks):
        return {code for chunk in chunks for code in codes_of.get(chunk, [])}

    for sid in ids:
        a, b, c = answers[sid], base[sid], cand[sid]
        b_ids, c_ids = _legal(b), _legal(c)
        llm = _llm_rules(c)
        row = {"id": sid, "decision": a["decision"], "codes": a["codes"], "text": a["text"],
               "ruleFired": _narrow_fired(b), "llmCalled": not _narrow_fired(c), "llmSuspects": [r[4:] for r in llm], "llmExceptions": _llm_exceptions(c),
               "baseLegal": b_ids, "candLegal": c_ids}
        if a["decision"] == "UNSUITABLE":
            gold = set(a["lawIds"])
            row["baseAllGold"] = bool(gold) and gold <= set(b_ids)
            row["candAllGold"] = bool(gold) and gold <= set(c_ids)
            row["baseCode"] = bool(set(a["codes"]) & coded(b_ids))
            row["candCode"] = bool(set(a["codes"]) & coded(c_ids))
            row["llmNamedGold"] = bool(set(a["codes"]) & set(row["llmSuspects"]))
        else:
            row["newCodes"] = sorted(coded(c_ids) - coded(b_ids))
        rows.append(row)
    for decision in ("UNSUITABLE", "SUITABLE"):
        group = [r for r in rows if r["decision"] == decision]
        miss = [r for r in group if not r["ruleFired"]]
        entry = {"rows": len(group), "ruleNotFired": len(miss),
                 "llmCalled": sum(r["llmCalled"] for r in group),
                 "llmSuspected": sum(bool(r["llmSuspects"]) for r in group),
                 "llmException": sum(bool(r["llmExceptions"]) for r in group)}
        if decision == "UNSUITABLE":
            for key in ("baseAllGold", "candAllGold", "baseCode", "candCode", "llmNamedGold"):
                entry[key] = sum(r[key] for r in group)
                entry[f"{key}_ruleNotFired"] = sum(r[key] for r in miss)
            entry["gained"] = [r["id"] for r in group if r["candAllGold"] and not r["baseAllGold"]]
            entry["lost"] = [r["id"] for r in group if r["baseAllGold"] and not r["candAllGold"]]
            entry["codeGained"] = [r["id"] for r in group if r["candCode"] and not r["baseCode"]]
            entry["codeLost"] = [r["id"] for r in group if r["baseCode"] and not r["candCode"]]
        else:
            entry["newViolationCodeRows"] = sum(bool(r["newCodes"]) for r in group)
            entry["newViolationCodeIds"] = [r["id"] for r in group if r["newCodes"]]
        summary[decision] = entry
    out = {"answer": str(args.answer), "base": str(args.base), "candidate": str(args.candidate),
           "answerSha256": hashlib.sha256(Path(args.answer).read_bytes()).hexdigest(),
           "summary": dict(summary), "rows": rows}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out["summary"], ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--dev", type=Path, required=True)
    b.add_argument("--train", type=Path)
    b.add_argument("--name", default="cp12", help="출력 파일 이름 앞부분")
    b.add_argument("--out-dir", type=Path, required=True)
    r = sub.add_parser("rewrite")
    r.add_argument("--out-dir", type=Path, required=True)
    s = sub.add_parser("score")
    s.add_argument("--answer", type=Path, required=True)
    s.add_argument("--base", type=Path, required=True)
    s.add_argument("--candidate", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    return {"build": build, "rewrite": rewrite, "score": score}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
