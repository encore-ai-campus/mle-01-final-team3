"""Verify the opt-in search path against a frozen same-index experiment."""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.experiment_legal_recall import count_chat_tokens, evaluate, read_inputs, summarize
from src.model.build_finetune_data import make_job
from src.retrieval.search_evidence import initialize_search
from src.supervisor.fixed_review import model_messages
from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval
from src.supervisor.violation_codes import allowed_codes, load_annex1_codes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--expected-rows", type=int, default=68)
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    experiment = json.loads(args.experiment.read_text(encoding="utf-8"))
    rows = read_inputs(args.input, args.expected_rows)
    hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in args.input}
    if hashes != experiment["input_sha256"]:
        raise ValueError("input hashes differ from frozen experiment")
    expected = {record["id"]: record for record in experiment["experiments"]["guard_r012_signal"]["records"]}
    if set(expected) != {row["id"] for row in rows}:
        raise ValueError("input case IDs differ from frozen experiment")

    service = initialize_search(experiment["index_version"], retriever="fused",
                                graph_expansion=False, legal_strategy="guarded_v8")
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True)
    codes = load_annex1_codes()
    code_for = lambda hit: ([] if hit.temporal_status in {"SCHEDULED", "EXPIRED"} else
                            allowed_codes(hit.document_title, hit.citation, hit.chunk_id, codes))
    actual = []
    mismatches = {}
    for count, row in enumerate(rows, 1):
        job = make_job(row)
        request = retrieval_request(job, date.fromisoformat(row["asOfDate"]))
        response = service.search_evidence(request)
        if response.status in {"FAILED", "PARTIAL"}:
            raise RuntimeError(f"{row['id']}: search status {response.status}")
        laws = [item for item in response.results if item.evidenceType == "LEGAL_PROVISION"]
        law_ids = [item.chunkId for item in laws]
        expected_ids = expected[row["id"]]["law_ids"]
        if law_ids != expected_ids:
            mismatches[row["id"]] = {"expected": expected_ids, "actual": law_ids}
        hits = [SimpleNamespace(chunk_id=item.chunkId, document_title=item.documentTitle,
                                citation=item.citation, temporal_status=item.temporalStatus,
                                text=item.quote) for item in laws]
        measured = {"id": row["id"], **evaluate(hits, row, code_for)}
        fixed = search_from_retrieval(response.model_dump(mode="json"), job)
        measured["prompt_tokens"] = count_chat_tokens(
            tokenizer, model_messages(row["text"], row["productCategory"], fixed))
        measured["token_overflow"] = (measured["prompt_tokens"]
                                      + experiment["settings"]["completion_reserve"]
                                      > experiment["settings"]["max_tokens"])
        if measured["prompt_tokens"] != expected[row["id"]]["prompt_tokens"]:
            mismatches.setdefault(row["id"], {})["prompt_tokens"] = {
                "expected": expected[row["id"]]["prompt_tokens"],
                "actual": measured["prompt_tokens"]}
        actual.append(measured)
        print(f"{count}/{len(rows)} {row['id']}", flush=True)

    baseline = {record["id"]: record for record in experiment["experiments"]["baseline_v7_1"]["records"]}
    output = {"input_sha256": hashes, "index_version": experiment["index_version"],
              "strategy": "guarded_v8", "summary": summarize(actual, baseline),
              "law_id_mismatches": mismatches}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"summary": output["summary"], "mismatch_count": len(mismatches)}, ensure_ascii=False))
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
