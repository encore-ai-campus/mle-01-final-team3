import argparse
import hashlib
import json
import math
import os
import runpy
from pathlib import Path
from time import perf_counter

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

FIELDS = {"sentenceId", "decision", "violationCode", "rationale", "evidenceIds", "caseIds"}
MAX_PROMPT_TOKENS = 4096
MAX_NEW_TOKENS = 512


def valid_prediction(prediction, supplied, allowed_codes):
    if not isinstance(prediction, dict) or prediction.keys() != FIELDS:
        return False
    if prediction["sentenceId"] != supplied["sentenceId"]:
        return False
    if not isinstance(prediction["rationale"], str) or not prediction["rationale"].strip():
        return False

    candidates = {entry["id"]: entry for entry in supplied["evidence"]}
    for field, is_case in (("evidenceIds", False), ("caseIds", True)):
        ids = prediction[field]
        if not isinstance(ids, list) or not all(isinstance(value, str) for value in ids):
            return False
        if len(set(ids)) != len(ids):
            return False
        if any(value not in candidates or (candidates[value]["kind"] == "CASE") != is_case for value in ids):
            return False

    code = prediction["violationCode"]
    if prediction["decision"] == "SUITABLE":
        return code is None
    return (
        prediction["decision"] == "UNSUITABLE"
        and isinstance(code, str)
        and code in allowed_codes
        and any(
            candidates[value]["kind"] == "LAW" and code in candidates[value].get("allowedCodes", [])
            for value in prediction["evidenceIds"]
        )
    )


def generate(messages, tokenizer, model):
    inputs = tokenizer.apply_chat_template(
        messages, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt"
    ).to(model.device)
    input_length = inputs["input_ids"].shape[1]
    if input_length > MAX_PROMPT_TOKENS:
        raise ValueError(f"Prompt has {input_length} tokens. Shorten the evidence while preserving the relevant text.")
    torch.cuda.synchronize()
    start = perf_counter()
    with torch.inference_mode():
        output = model.generate(
            **inputs, do_sample=False, max_new_tokens=MAX_NEW_TOKENS
        )
    torch.cuda.synchronize()
    return tokenizer.decode(output[0, input_length:], skip_special_tokens=True).strip(), perf_counter() - start


def rate(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--adapter")
    parser.add_argument("--high-risk-codes", nargs="+", default=[])
    args = parser.parse_args()
    if args.out.exists():
        parser.error(f"Output already exists: {args.out}")

    allowed_codes = runpy.run_path("codes.py")["VIOLATION_CODES"]
    if set(args.high_risk_codes) - allowed_codes:
        parser.error("The high-risk codes must be included in codes.py.")
    dataset_bytes = args.dataset.read_bytes()
    rows = [json.loads(line) for line in dataset_bytes.decode("utf-8-sig").splitlines() if line.strip()]
    if not rows:
        parser.error("The dataset is empty.")

    base_dir = Path(os.environ["ADGUARD_BASE_DIR"])
    tokenizer = AutoTokenizer.from_pretrained(base_dir, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(
        base_dir, dtype=torch.bfloat16, device_map={"": 0}, local_files_only=True
    )
    if args.adapter:
        model = PeftModel.from_pretrained(model, args.adapter, local_files_only=True)
    model.eval()
    generate(rows[0]["prompt"], tokenizer, model)  # Warm-up, excluded from p95.
    torch.cuda.reset_peak_memory_stats()

    predictions = []
    for line_no, row in enumerate(rows, start=1):
        supplied = json.loads(row["prompt"][-1]["content"])
        gold = json.loads(row["completion"][0]["content"])
        if gold["decision"] not in {"SUITABLE", "UNSUITABLE"}:
            raise ValueError(f"Unknown gold decision at example {line_no}.")
        if gold["decision"] == "UNSUITABLE" and gold["violationCode"] not in allowed_codes:
            raise ValueError(f"Unknown gold violation code at example {line_no}.")
        raw, seconds = generate(row["prompt"], tokenizer, model)
        try:
            candidate = json.loads(raw)
        except json.JSONDecodeError:
            candidate = None
        prediction = candidate if valid_prediction(candidate, supplied, allowed_codes) else None
        retrieved = {item["id"] for item in supplied["evidence"]}
        cited = set(prediction["evidenceIds"]) if prediction else set()
        gold_ids = set(gold["evidenceIds"])
        predictions.append({
            "example": line_no,
            "sentenceId": supplied["sentenceId"],
            "gold": gold,
            "prediction": prediction,
            "raw": raw,
            "seconds": round(seconds, 4),
            "detected": bool(prediction and prediction["decision"] == "UNSUITABLE"),
            "correctCode": bool(
                prediction and prediction["decision"] == "UNSUITABLE"
                and prediction["violationCode"] == gold["violationCode"]
            ),
            "goldEvidenceRetrieved": bool(retrieved & gold_ids),
            "goldEvidenceCited": bool(cited & gold_ids),
        })

    positives = [row for row in predictions if row["gold"]["decision"] == "UNSUITABLE"]
    negatives = [row for row in predictions if row["gold"]["decision"] == "SUITABLE"]
    high_risk = [row for row in positives if row["gold"]["violationCode"] in args.high_risk_codes]
    with_evidence = [row for row in positives if row["gold"]["evidenceIds"]]
    invalid = sum(row["prediction"] is None for row in predictions)
    durations = sorted(row["seconds"] for row in predictions)
    metrics = {
        "samples": len(predictions),
        "positive_samples": len(positives),
        "negative_samples": len(negatives),
        "high_risk_samples": len(high_risk),
        "high_risk_missed": sum(not row["detected"] for row in high_risk) if high_risk else None,
        "high_risk_codes": args.high_risk_codes,
        "unsuitable_recall": rate(sum(row["detected"] for row in positives), len(positives)),
        "suitable_false_positive_rate": rate(sum(row["detected"] for row in negatives), len(negatives)),
        "violation_code_accuracy": rate(sum(row["correctCode"] for row in positives), len(positives)),
        "gold_evidence_retrieval_rate": rate(
            sum(row["goldEvidenceRetrieved"] for row in with_evidence), len(with_evidence)
        ),
        "gold_evidence_citation_rate": rate(
            sum(row["goldEvidenceCited"] for row in with_evidence), len(with_evidence)
        ),
        "invalid_outputs": invalid,
        "invalid_output_rate": rate(invalid, len(predictions)),
        "inference_p95_seconds": durations[math.ceil(0.95 * len(durations)) - 1],
        "gpu_peak_reserved_mib": round(torch.cuda.max_memory_reserved() / 1024**2),
    }
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "predictions.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in predictions), encoding="utf-8"
    )
    (args.out / "metrics.json").write_text(
        json.dumps({
            "dataset": str(args.dataset),
            "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
            "base_revision": base_dir.name,
            "adapter": args.adapter,
            "max_new_tokens": MAX_NEW_TOKENS,
            "metrics": metrics,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
