"""AI 원료 판정을 원천 제품·마스터 청크와 대조하고 위험 연결을 보류한다."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import unicodedata

from src.graph_loading.extraction_loader import record_rows
from src.graph_loading.ingredient_mapping import MasterIndex, name_key


def key(value: str | None) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", value or "").casefold() if c.isalnum())


def source_forms(candidate: dict) -> set[str]:
    values = [candidate["name"]]
    for field, value in candidate.get("source_names", {}).items():
        values.extend(re.split(r"[,;/]", value) if field == "RAWMTRL_NCKNM" else [value])
    return {key(value) for value in values if value}


def audit_case(row: dict, *, exact_master_ids: set[str] | None = None) -> dict:
    result = dict(row)
    result["ai_draft"] = dict(row["ai_draft"])
    raw = row["raw_name"] or ""
    base = key(re.sub(r"\([^)]*\)$", "", raw).strip())
    candidates = row["candidate_masters"]
    exact = [c for c in candidates if base in source_forms(c)]
    if exact_master_ids is None:
        exact_master_ids = {c["ingredient_id"] for c in exact}
    draft = result["ai_draft"]
    chosen = next((c for c in candidates if c["ingredient_id"] == draft.get("master_id")), None)
    explicit_number = re.search(r"(\d{4})\s*-\s*(\d+)", raw)
    number = f"{explicit_number.group(1)}-{int(explicit_number.group(2))}" if explicit_number else None
    flags = []
    if draft["decision"] == "MATCH":
        if chosen is None:
            flags.append("unknown_selected_master")
        else:
            if base not in source_forms(chosen) and not (number and chosen.get("recognition_no") == number):
                flags.append("no_exact_source_form")
            if number and chosen.get("recognition_no") != number:
                flags.append("recognition_number_conflict")
            if "고시형" in raw and chosen.get("recognition_no") and not number:
                flags.append("notified_vs_recognized")
        if len(exact_master_ids) > 1 and not number:
            flags.append("multiple_exact_sources_full_index")
    elif draft["decision"] == "NO_MATCH" and exact_master_ids:
        flags.append("no_match_with_exact_candidate")
    result["source_audit_flags"] = flags
    if flags:
        result["ai_initial_draft"] = draft
        result["ai_draft"] = {**draft, "decision": "UNRESOLVED", "master_id": None,
                              "reason": "원천 대조 보류: " + ", ".join(flags),
                              "evidence_chunk_ids": [row["product_chunk_id"]], "confidence": "low"}
    return result


def audit_file(draft_path: Path, product_input: Path, output: Path, summary_path: Path) -> dict:
    source_pi = {}
    for line in product_input.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        nodes, _, _ = record_rows(record)
        for node in nodes:
            if node["label"] == "ProductIngredient":
                source_pi[node["key"]["ingredient_occurrence_id"]] = (
                    node["props"].get("name"), record["source"]["chunk_id"])
    index = MasterIndex.build()
    rows = [json.loads(line) for line in draft_path.read_text(encoding="utf-8").splitlines()]
    audited = []
    flags = Counter()
    for row in rows:
        observed = source_pi.get(row["ingredient_occurrence_id"])
        if observed != (row["raw_name"], row["product_chunk_id"]):
            raise ValueError(f"product source mismatch: {row['case_id']}")
        for candidate in row["candidate_masters"]:
            master = index.masters.get(candidate["ingredient_id"])
            if (master is None or master.name != candidate["name"] or
                    master.chunk["chunk_id"] != candidate["source_chunk_id"] or
                    master.recognition_no != candidate.get("recognition_no") or
                    any(json.loads(master.chunk["text"]).get(field) != value
                        for field, value in candidate.get("source_names", {}).items())):
                raise ValueError(f"master source mismatch: {row['case_id']}")
        base_name = re.sub(r"\([^)]*\)$", "", row["raw_name"] or "").strip()
        master_key = name_key(base_name)
        exact_ids = set(index.by_name.get(master_key, set())) | set(index.by_alias.get(master_key, set()))
        result = audit_case(row, exact_master_ids=exact_ids)
        flags.update(result["source_audit_flags"])
        audited.append(result)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for row in audited:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary = {"source_records_checked": len(rows), "flagged_cases": sum(bool(r["source_audit_flags"]) for r in audited),
               "flags": dict(sorted(flags.items())),
               "ai_decisions_before": dict(Counter(r["ai_initial_draft"]["decision"] if r["source_audit_flags"]
                                               else r["ai_draft"]["decision"] for r in audited)),
               "ai_decisions_after": dict(Counter(r["ai_draft"]["decision"] for r in audited))}
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--product-input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit_file(args.draft, args.product_input, args.output, args.summary), ensure_ascii=False))


if __name__ == "__main__":
    main()
