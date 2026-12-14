"""Create a source scoped second-pass decision table for the 2026-12-14 orphan review.

This script changes no extraction input or database. It preserves the first-pass CSV.
"""

import csv
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/evidence/orphan_decision_worklist_2026-12-14.csv"
OUTPUT = ROOT / "docs/evidence/orphan_decision_worklist_second_pass_2026-12-14.csv"


def decide(row: dict) -> tuple[str, str]:
    label, chunk, mention = row["label"], row["source_chunk_id"], row["mention"]
    if label == "EnforcementAction":
        return "EXCLUDE", "sanction_schedule_or_anonymized_example_not_individual_action"
    if label == "Case":
        return "EXCLUDE", "no_identified_advertising_case_in_source"
    if label == "Product":
        return "EXCLUDE", "ocr_mention_without_product_identity"
    if label == "Ingredient":
        if (chunk.startswith("f32c7bd98edadb61:PG009:")
                or chunk.startswith("bb1dc11e08c909cb:PG061:")
                or chunk.startswith("bb1dc11e08c909cb:PG056:")
                or chunk.startswith("f32c7bd98edadb61:PG027:")
                or chunk.startswith("f32c7bd98edadb61:PG079:")
                or mention in {"DEHP", "교배종", "식이섬유", "가수분해물", "식육"}):
            return "EXCLUDE", "category_or_nonfood_material_not_source_ingredient_master"
        return "ALLOW", "source_ingredient_reference_without_product_mapping"
    if label == "AdvertisementClaim":
        if (chunk.startswith("b0936351581da6bb:")
                or chunk.startswith("bb1dc11e08c909cb:")
                or chunk == "f32c7bd98edadb61:PG079:S0221"
                or chunk == "f32c7bd98edadb61:PG054:S0080"
                or chunk == "fdb75433e5ba9e14:PG012:S0055"
                or mention in {"붓기차", "oo수", "가렵고붓는증싱", "부인병", "고혈압", "비만", "노화", "독감"}):
            return "EXCLUDE", "notice_category_or_fragment_not_advertising_claim"
        if row["final_reason"] == "missing_violation_code":
            return "ALLOW", "source_ad_phrase_candidate_code_relation_unconfirmed"
        return "ALLOW", "source_ad_phrase_candidate_without_confirmed_relation"
    raise ValueError(f"unexpected HOLD label: {label}")


def main() -> None:
    with SOURCE.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames
        rows = list(reader)
    if len(rows) != 416 or Counter(r["final_decision"] for r in rows)["HOLD"] != 218:
        raise ValueError("first-pass worklist changed; review the decision rules")
    now = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    for row in rows:
        if row["final_decision"] != "HOLD":
            continue
        row["final_decision"], row["final_reason"] = decide(row)
        row["reviewer"] = "Codex AI 2차"
        row["reviewed_at"] = now
        row["review_stage"] = "AI_SECOND_PASS_SCOPE"
        row["action_reference"] = "scripts/resolve_orphan_hold.py"
    if any(r["final_decision"] == "HOLD" for r in rows):
        raise ValueError("unresolved HOLD")
    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print({"output": str(OUTPUT), "decisions": dict(Counter(r["final_decision"] for r in rows)),
           "second_pass": dict(Counter(r["final_decision"] for r in rows if r["review_stage"] == "AI_SECOND_PASS_SCOPE"))})


if __name__ == "__main__":
    main()
