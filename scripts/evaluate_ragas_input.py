"""Evaluate a completed RAGAS JSONL dataset.

Rows with a missing answer or empty contexts are reported and skipped. This is
intentional: the current input file is a staging file until retrieval and
answer generation have populated those fields.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from datasets import Dataset
from langchain_openai import ChatOpenAI
from ragas import evaluate
from ragas.llms import LangchainLLMWrapper
from ragas.metrics.collections import ContextPrecision, ContextRecall, Faithfulness

TARGETS = {
    "faithfulness": 0.85,
    "context_recall": 0.80,
    "context_precision": 0.80,
}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def find_redteam_file(directory: Path) -> Path:
    for path in directory.glob("*.jsonl"):
        try:
            if read_jsonl(path)[:1][0].get("record_type") == "redteam_case":
                return path
        except (IndexError, json.JSONDecodeError):
            pass
    raise FileNotFoundError("redteam_case JSONL not found")


def prepare_input(input_path: Path, output_path: Path, redteam_path: Path | None) -> None:
    rows = read_jsonl(input_path)
    existing_ids = {row.get("metadata", {}).get("source_case_id") for row in rows}
    for row in rows:
        row["user_input"] = row.get("user_input") or row.get("question", "")
        row["reference_contexts"] = row.get("reference_contexts", row.get("contexts", []))
        metadata = row.setdefault("metadata", {})
        metadata.setdefault("case_type", "search_golden")
        metadata["contexts_source"] = metadata.get("contexts_source", "gold_reference_pending_actual_retrieval")
        metadata["answer_status"] = "pending" if not row.get("answer") else "generated"
        metadata.setdefault("as_of_date", "2026-12-21")
        metadata.setdefault("corpus_version", "pending_rag_index")
        metadata.setdefault("policy_version", "pending_policy_release")
    if redteam_path:
        for item in read_jsonl(redteam_path):
            if item.get("case_id") in existing_ids:
                continue
            decision = "UNSUITABLE" if item.get("is_violation") else "SUITABLE"
            metadata = {
                "source_case_id": item.get("case_id"),
                "case_type": "redteam_search_evidence_hallucination",
                "advertisement_copy": item.get("advertisement_copy"),
                "product_category": item.get("product_category"),
                "product_facts": item.get("product_facts"),
                "expected_decision": decision,
                "violation_type_code": item.get("violation_type_code"),
                "paired_case_id": item.get("paired_case_id"),
                "target_failure": item.get("target_failure", []),
                "relevant_chunk_ids": item.get("answer", {}).get("relevant_chunk_ids", []),
                "allowed_answer_chunk_ids": item.get("answer", {}).get("allowed_answer_chunk_ids", []),
                "contexts_source": "not_retrieved",
                "answer_status": "pending",
                "as_of_date": "2026-12-21",
                "corpus_version": "pending_rag_index",
                "policy_version": "pending_policy_release",
            }
            rows.append({
                "user_input": item.get("query", ""), "question": item.get("query", ""),
                "ground_truth": f"Decision: {decision}. Violation type code: {item.get('violation_type_code')}. {item.get('rationale', '')}",
                "reference_contexts": [], "contexts": [], "answer": None, "metadata": metadata,
            })
    write_jsonl(output_path, rows)


def write_search_input(ragas_path: Path, output_path: Path) -> None:
    rows = read_jsonl(ragas_path)
    search_rows = []
    for row in rows:
        metadata = row.get("metadata", {})
        facts = metadata.get("product_facts") or {}
        search_rows.append({"id": metadata.get("source_case_id"), "text": row.get("user_input") or row.get("question"),
                            "productCategory": metadata.get("product_category"),
                            "recognitionNo": facts.get("recognition_no"), "asOfDate": metadata.get("as_of_date", "2026-12-21")})
    write_jsonl(output_path, search_rows)


def load_rows(path: Path) -> tuple[list[dict], list[dict]]:
    ready: list[dict] = []
    skipped: list[dict] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        reasons = []
        ground_truth = str(row.get("ground_truth") or "")
        if not ground_truth.startswith("Decision:"):
            reasons.append("ground_truth_missing_decision")
        if "Violation type code:" not in ground_truth:
            reasons.append("ground_truth_missing_violation_code")
        if not row.get("metadata", {}).get("ground_truth_complete", True):
            reasons.append("ground_truth_incomplete")
        if not isinstance(row.get("question"), str) or not row["question"].strip():
            reasons.append("missing_question")
        if not isinstance(row.get("ground_truth"), str) or not row["ground_truth"].strip():
            reasons.append("missing_ground_truth")
        if not isinstance(row.get("answer"), str) or not row["answer"].strip():
            reasons.append("missing_answer")
        if not isinstance(row.get("contexts"), list) or not row["contexts"]:
            reasons.append("empty_contexts")
        if any(not isinstance(context, str) or not context.strip() for context in row.get("contexts", [])):
            reasons.append("invalid_context")
        if reasons:
            skipped.append({"line": line_no, "case_id": row.get("metadata", {}).get("source_case_id"), "reasons": reasons})
        else:
            ready.append({
                "user_input": row.get("user_input") or row["question"],
                "question": row["question"],
                "ground_truth": row["ground_truth"],
                "contexts": row["contexts"],
                "answer": row["answer"],
            })
    return ready, skipped


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="data/data_evaluation/ragas_input_v1.jsonl")
    parser.add_argument("--output", default="data/data_evaluation/ragas_results_v1.jsonl")
    parser.add_argument("--skipped-output", default="data/data_evaluation/ragas_skipped_v1.jsonl")
    parser.add_argument("--summary-output", default="data/data_evaluation/ragas_summary_v1.json")
    parser.add_argument("--model", default=os.getenv("RAGAS_EVAL_MODEL", "gpt-4o-mini"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--prepare", action="store_true", help="Normalize schema and append red-team cases to a separate output")
    parser.add_argument("--prepared-input", default="data/data_evaluation/ragas_input_prepared_v1.jsonl")
    parser.add_argument("--redteam-input", default=None)
    parser.add_argument("--search-input-output", default=None, help="Also write search-engine input JSONL")
    args = parser.parse_args()

    input_path = Path(args.input)
    if args.prepare:
        redteam_path = Path(args.redteam_input) if args.redteam_input else find_redteam_file(input_path.parent)
        prepare_input(input_path, Path(args.prepared_input), redteam_path)
        input_path = Path(args.prepared_input)
        if args.search_input_output:
            write_search_input(input_path, Path(args.search_input_output))
    ready, skipped = load_rows(input_path)
    if args.limit is not None:
        ready = ready[: args.limit]
    Path(args.skipped_output).write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in skipped), encoding="utf-8"
    )
    if not ready:
        print(f"No evaluable rows. Skipped {len(skipped)} rows; see {args.skipped_output}.")
        return 2
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY is required for RAGAS evaluation.")

    llm = LangchainLLMWrapper(ChatOpenAI(model=args.model, temperature=0))
    metrics = [
        Faithfulness(llm=llm),
        ContextRecall(llm=llm),
        ContextPrecision(llm=llm),
    ]
    result = evaluate(Dataset.from_list(ready), metrics=metrics)
    scores_df = result.to_pandas()
    scores = scores_df.to_dict(orient="records")
    Path(args.output).write_text(
        "".join(json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in scores), encoding="utf-8"
    )
    summary = {"input": args.input, "evaluated_rows": len(scores), "skipped_rows": len(skipped), "targets": TARGETS, "metrics": {}}
    for metric_name, target in TARGETS.items():
        if metric_name in scores_df.columns:
            mean_score = float(scores_df[metric_name].mean())
            summary["metrics"][metric_name] = {
                "mean": mean_score,
                "target": target,
                "met": mean_score >= target,
            }
    Path(args.summary_output).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Evaluated {len(scores)} rows; skipped {len(skipped)} rows.")
    print(f"Results: {args.output}")
    print(f"Skipped: {args.skipped_output}")
    print(f"Summary: {args.summary_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
