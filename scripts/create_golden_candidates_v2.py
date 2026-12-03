"""Generate the v2 pilot golden-set candidates.

The v1 candidate definitions live in ``scripts/create_golden_candidates_v1.py``.
This file deliberately imports those definitions instead of copying them, so a
move of this script does not change the data-source paths embedded in records.

The output is written to ``data/data_evaluation`` relative to the repository
root, unless ``--output-dir`` is supplied.  Existing v1 files are not modified.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any


SCRIPT_PATH = Path(__file__).resolve()
ROOT = SCRIPT_PATH.parent.parent if SCRIPT_PATH.parent.name == "scripts" else SCRIPT_PATH.parent
DEFAULT_OUTPUT_DIR = ROOT / "data" / "data_evaluation"
GUIDELINE_VERSION = "v2.1"
AS_OF_DATE = "2026-12-02"
EXCLUDED_RECOGNITION_NOS = {
    "2007-7", "2007-10", "2007-11", "2007-13",
    "2008-52", "2010-40", "2019-2", "2019-11",
}


def stable_group(source_id: str) -> str:
    return f"G-{hashlib.sha1(source_id.encode('utf-8')).hexdigest()[:12]}"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
    )


def ensure_common_schema(rows: list[dict[str, Any]]) -> None:
    """Add the shared nullable recognitionNo field to every candidate type."""
    for row in rows:
        row.setdefault("recognitionNo", None)


def build_records() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    # Load v1 by file path rather than package import.  This works when the
    # script is launched from the repository root, from scripts/, or elsewhere.
    v1_path = ROOT / "scripts" / "create_golden_candidates_v1.py"
    if not v1_path.is_file():
        raise FileNotFoundError(f"v1 generator not found: {v1_path}")
    spec = importlib.util.spec_from_file_location("golden_candidates_v1", v1_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load v1 generator: {v1_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    EXTRACTION, MODEL, SEARCH = module.EXTRACTION, module.MODEL, module.SEARCH

    search = copy.deepcopy(SEARCH)
    extraction = copy.deepcopy(EXTRACTION)
    model = copy.deepcopy(MODEL)

    for row in model:
        row["guidelineVersion"] = GUIDELINE_VERSION
        row["asOfDate"] = AS_OF_DATE
        row["split"] = "validation"
        row["recognitionNo"] = None

        # General-food inputs do not carry product facts in production.
        if row["id"] in {"M0001", "M0002"}:
            row["productFacts"] = []
            row["requiresProductFacts"] = False

        # This is the only current individual-recognition sample.  The value
        # is copied from the source FACT record, not inferred from ad text.
        if row["id"] == "M0003":
            row["recognitionNo"] = "2023-40"
            row["productFacts"] = [
                {**fact, "recognitionNo": "2023-40"}
                for fact in row.get("productFacts", [])
            ]
            row["requiresProductFacts"] = True

        if row.get("recognitionNo") in EXCLUDED_RECOGNITION_NOS:
            raise ValueError(f"{row['id']}: excluded recognitionNo {row['recognitionNo']}")

        # Recompute the deterministic group id when a source id is present.
        if row.get("sourceId"):
            row["groupId"] = stable_group(row["sourceId"])

    # Keep the combined file schema consistent with the model records only;
    # the three typed candidate files remain separate below.
    return search, extraction, model


def validate_model(rows: list[dict[str, Any]]) -> None:
    ids = {row["id"] for row in rows}
    if ids != {"M0001", "M0002", "M0003", "M0004", "M0005"}:
        raise ValueError(f"unexpected model candidate ids: {sorted(ids)}")
    for row in rows:
        if "recognitionNo" not in row:
            raise ValueError(f"{row['id']}: recognitionNo is required")
        if row["productCategory"] != "HEALTH_FUNCTIONAL_FOOD" and row["recognitionNo"] is not None:
            raise ValueError(f"{row['id']}: only health-functional food may have recognitionNo")
        if row["productCategory"] == "GENERAL_FOOD" and row.get("productFacts"):
            raise ValueError(f"{row['id']}: general-food productFacts must be []")
        if row["id"] == "M0003" and row["recognitionNo"] != "2023-40":
            raise ValueError("M0003 must use recognitionNo=2023-40")

        # Every cited non-case evidence must exist in the snapshot and a
        # selected violation code must be allowed by at least one LAW item.
        snapshots = {item["id"]: item for item in row.get("evidenceSnapshot", [])}
        for evidence_id in row.get("evidenceIds", []):
            if evidence_id not in snapshots or snapshots[evidence_id]["kind"] == "CASE":
                raise ValueError(f"{row['id']}: evidenceIds is not traceable: {evidence_id}")
        code = row.get("violationCode")
        if code and not any(code in item.get("allowedCodes", []) for item in snapshots.values() if item["kind"] == "LAW"):
            raise ValueError(f"{row['id']}: violationCode is not supported by cited LAW evidence")


def prepare_splits(model: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Make disjoint validation/test files from the reviewed candidates."""
    validation, test = [], []
    for index, row in enumerate(model):
        target = copy.deepcopy(row)
        target["split"] = "validation" if index < 3 else "test"
        (validation if index < 3 else test).append(target)
    groups = {row["groupId"]: row["split"] for row in validation + test}
    if len(groups) != len(validation) + len(test):
        raise ValueError("validation/test contain duplicate groupId values")
    return validation, test


def load_approved_train(path: Path | None, held_out_groups: set[str]) -> list[dict[str, Any]]:
    """Load 50 genuinely approved train rows; never bootstrap by duplication."""
    if path is None:
        return []
    rows = read_jsonl(path)
    if len(rows) < 50:
        raise ValueError(f"approved train source needs at least 50 rows, got {len(rows)}")
    rows = rows[:50]
    ids = [row.get("id") for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("approved train source contains duplicate ids")
    if any(row.get("reviewStatus") != "APPROVED" for row in rows):
        raise ValueError("approved train source contains non-APPROVED rows")
    placeholder_rows = [
        row.get("id") for row in rows
        if str(row.get("sourceId", "")).startswith(("bootstrap-", "TODO-"))
        or str(row.get("text", "")).strip() in {"", "TODO"}
        or str(row.get("sourceRef", {}).get("pathOrUrl", "")).strip() in {"", "TODO"}
    ]
    if placeholder_rows:
        raise ValueError(
            "approved train source contains bootstrap/placeholder rows; "
            f"replace with real advertisements: {placeholder_rows[:10]}"
        )
    if any(row.get("sourceType") != "PROJECT_AD" for row in rows):
        raise ValueError("approved train rows must have sourceType=PROJECT_AD")
    if any(row.get("groupId") in held_out_groups for row in rows):
        raise ValueError("train/validation/test groupId leakage detected")
    for row in rows:
        row["split"] = "train"
    return rows


def write_train_template(path: Path, count: int = 50) -> None:
    """Create an explicit, non-approved worksheet for human labeling."""
    rows = []
    for index in range(1, count + 1):
        rows.append({
            "id": f"M{1000 + index}",
            "sourceId": f"TODO-source-{index:04d}",
            "groupId": f"TODO-group-{index:04d}",
            "sourceType": "PROJECT_AD",
            "sourceRef": {"pathOrUrl": "TODO", "documentId": "TODO", "chunkId": None, "locator": "TODO", "documentVersion": None},
            "reviewStatus": "DRAFT",
            "labeler": "TODO",
            "reviewer": None,
            "reviewedAt": None,
            "guidelineVersion": GUIDELINE_VERSION,
            "holdReason": "Fill from a real advertisement and review evidence before approval",
            "split": "train",
            "advertisementText": "TODO",
            "sentenceId": "s1",
            "text": "TODO",
            "context": "",
            "productCategory": "GENERAL_FOOD",
            "productFacts": [],
            "recognitionNo": None,
            "asOfDate": AS_OF_DATE,
            "decision": None,
            "violationCode": None,
            "additionalViolationCodes": [],
            "candidateCodes": [],
            "evidenceIds": [],
            "caseIds": [],
            "evidenceSnapshot": [],
            "rationale": "TODO",
        })
    write_jsonl(path, rows)


def extract_ad_review_candidates(input_dir: Path, output_path: Path, limit: int | None = 50) -> int:
    """Convert source-confirmed AdvertisementClaim extractions to DRAFT rows.

    This extracts only text and provenance.  It intentionally does not infer
    product category, decision, violation code, or approval status.
    """
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    files = sorted([*input_dir.glob("*.json"), *input_dir.glob("*.jsonl")])
    for path in files:
        lines = path.read_text(encoding="utf-8").splitlines() if path.suffix == ".jsonl" else [path.read_text(encoding="utf-8")]
        for line in lines:
            if not line.strip():
                continue
            try:
                doc = json.loads(line)
            except json.JSONDecodeError:
                continue
            source = doc.get("source") or {}
            claims = [e for e in doc.get("entities", [])
                      if e.get("entity_type") == "AdvertisementClaim"
                      and e.get("extraction_status") == "source_confirmed"]
            if not claims or not source.get("chunk_id"):
                continue
            source_id = f"{source.get('document_id')}:{source.get('chunk_id')}"
            if source_id in seen:
                continue
            seen.add(source_id)
            text = ", ".join(dict.fromkeys(str(e.get("mention", "")).strip() for e in claims if e.get("mention")))
            if not text:
                continue
            candidate_id = f"AD-{len(candidates) + 1:04d}"
            evidence_id = f"case:{source_id}"
            row = {
                "id": candidate_id, "legacyId": None, "sourceId": source_id,
                "groupId": stable_group(source_id), "sourceType": "PUBLIC_DOCUMENT",
                "sourceRef": {"pathOrUrl": source.get("source_path"), "documentId": source.get("document_id"),
                              "chunkId": source.get("chunk_id"), "locator": source.get("source_span"), "documentVersion": None},
                "reviewStatus": "DRAFT", "labeler": "extraction-v2", "reviewer": None, "reviewedAt": None,
                "guidelineVersion": GUIDELINE_VERSION, "holdReason": "Human review required",
                "split": "train", "advertisementText": text, "sentenceId": "s1", "text": text,
                "context": "", "productCategory": None, "productFacts": [], "recognitionNo": None,
                "asOfDate": AS_OF_DATE, "policyMode": "CURRENT", "policyVersion": None,
                "decision": None, "violationCode": None, "additionalViolationCodes": [],
                "codeSelectionReason": None, "candidateCodes": [], "rationale": None,
                "evidenceIds": [], "caseIds": [evidence_id],
                "evidenceSnapshot": [{"id": evidence_id, "kind": "CASE", "documentTitle": source.get("document_id"),
                                      "provision": None, "quote": text, "version": None, "effectiveFrom": None,
                                      "allowedCodes": [], "conditions": [],
                                      "sourceRef": {"pathOrUrl": source.get("source_path"), "documentId": source.get("document_id"),
                                                    "chunkId": source.get("chunk_id"), "locator": source.get("source_span"), "documentVersion": None}}],
                "requiresConditions": False, "requiresProductFacts": False,
            }
            candidates.append(row)
            if limit and len(candidates) >= limit:
                write_jsonl(output_path, candidates)
                return len(candidates)
    write_jsonl(output_path, candidates)
    return len(candidates)


def source_status() -> dict[str, Any]:
    paths = [
        ROOT / "data" / "data_chunking" / "records" / "3422fc7d2d8aad23.jsonl",
        ROOT / "data" / "data_chunking" / "records" / "389128677e1eb090.jsonl",
    ]
    return {"requiredRecords": [str(path.relative_to(ROOT)) for path in paths],
            "available": [path.is_file() for path in paths],
            "allAvailable": all(path.is_file() for path in paths)}


def load_extra_search(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    rows = read_jsonl(path)
    if not 10 <= len(rows) <= 20:
        raise ValueError(f"extra search set must contain 10-20 rows, got {len(rows)}")
    for row in rows:
        row.setdefault("recognitionNo", None)
        if row.get("reviewStatus") not in {"DRAFT", "HOLD", "APPROVED"}:
            raise ValueError(f"{row.get('id')}: invalid reviewStatus")
        if not row.get("sourceRef", {}).get("chunkId"):
            raise ValueError(f"{row.get('id')}: sourceRef.chunkId is required")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate v2 golden-set candidates")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--approved-train", type=Path, default=None,
                        help="optional JSONL with >=50 APPROVED, group-disjoint train rows")
    parser.add_argument("--train-template", type=Path, default=None,
                        help="write 50 DRAFT rows for human labeling; never marks them APPROVED")
    parser.add_argument("--extract-ad-candidates", type=Path, default=None,
                        help="extract source-confirmed AdvertisementClaim rows from this directory")
    parser.add_argument("--ad-candidates-output", type=Path, default=DEFAULT_OUTPUT_DIR / "ad_review_candidates_v2.jsonl")
    parser.add_argument("--extra-search-candidates", type=Path, default=None,
                        help="optional 10-20 row labeled search-evaluation JSONL")
    args = parser.parse_args()
    output_dir = args.output_dir.expanduser()
    if not output_dir.is_absolute():
        output_dir = ROOT / output_dir
    output_dir = output_dir.resolve()

    if args.extract_ad_candidates:
        input_dir = args.extract_ad_candidates.expanduser()
        if not input_dir.is_absolute():
            input_dir = ROOT / input_dir
        output_path = args.ad_candidates_output.expanduser()
        if not output_path.is_absolute():
            output_path = ROOT / output_path
        count = extract_ad_review_candidates(input_dir.resolve(), output_path.resolve())
        print(f"extracted {count} DRAFT advertisement candidates to {output_path.resolve()}")
        return

    if args.train_template:
        template_path = args.train_template.expanduser()
        if not template_path.is_absolute():
            template_path = ROOT / template_path
        write_train_template(template_path.resolve())
        print(f"wrote 50 DRAFT train rows to {template_path.resolve()}")
        return

    search, extraction, model = build_records()
    ensure_common_schema(search + extraction + model)
    validate_model(model)
    extra_search = load_extra_search(args.extra_search_candidates)
    validation, test = prepare_splits(model)
    held_out_groups = {row["groupId"] for row in validation + test}
    train = load_approved_train(args.approved_train, held_out_groups)
    write_jsonl(output_dir / "search_candidates_v2.jsonl", search)
    write_jsonl(output_dir / "extraction_candidates_v2.jsonl", extraction)
    write_jsonl(output_dir / "model_candidates_v2.jsonl", model)
    write_jsonl(output_dir / "evaluation_candidates_v2.jsonl", search + extraction + model)
    if extra_search:
        write_jsonl(output_dir / "search_candidates_extra_v2.jsonl", extra_search)
    write_jsonl(output_dir / "validation_v2.jsonl", validation)
    write_jsonl(output_dir / "test_v2.jsonl", test)
    if train:
        write_jsonl(output_dir / "train_v2.jsonl", train)

    review = {
        "m0005": {"status": "REVIEW_REQUIRED", "reason": "GENERAL_FOOD decision/evidence requires domain review"},
        "sourceRecords": source_status(),
        "approvedTrain": {"status": "READY" if train else "PENDING", "count": len(train)},
        "labelingRules": {
            "recognitionNoSourceField": "HF_FNCLTY_MTRAL_RCOGN_NO",
            "generalFoodAndUnverified": None,
            "normalization": "YYYY-N",
            "excluded": sorted(EXCLUDED_RECOGNITION_NOS),
        },
    }
    (output_dir / "gold_review_report_v2.json").write_text(
        json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    manifest = {
        "schemaVersion": "golden-set-v2",
        "guidelineVersion": GUIDELINE_VERSION,
        "asOfDate": AS_OF_DATE,
        "splitFiles": {
            "search": "search_candidates_v2.jsonl",
            "extraction": "extraction_candidates_v2.jsonl",
            "model": "model_candidates_v2.jsonl",
            "all": "evaluation_candidates_v2.jsonl",
            "validation": "validation_v2.jsonl",
            "test": "test_v2.jsonl",
            **({"extraSearch": "search_candidates_extra_v2.jsonl"} if extra_search else {}),
        },
        "splitCounts": {"search": len(search), "extraction": len(extraction), "model": len(model), "all": len(search + extraction + model),
                        "train": len(train), "validation": len(validation), "test": len(test)},
        "recognitionNoPolicy": {
            "sourceField": "HF_FNCLTY_MTRAL_RCOGN_NO",
            "format": "YYYY-N",
            "excluded": sorted(EXCLUDED_RECOGNITION_NOS),
        },
        "notes": [
            "M0001 and M0002 use empty productFacts to match production input.",
            "M0003 carries recognitionNo=2023-40 from the source FACT record.",
            "Candidate records are DRAFT/HOLD and require human approval before training.",
            "No synthetic bootstrap train rows are generated; pass --approved-train for 50 approved rows.",
            f"Additional search candidates: {len(extra_search)}" if extra_search else "No additional search candidates supplied.",
        ],
    }
    (output_dir / "gold_manifest_v2.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"generated {len(search) + len(extraction) + len(model)} v2 candidates in {output_dir}")


if __name__ == "__main__":
    main()
