from __future__ import annotations

import hashlib
import json
from pathlib import Path


def project_root() -> Path:
    here = Path(__file__).resolve().parent
    for p in (here, *here.parents):
        if (p / "data").is_dir() and (p / ".git").exists():
            return p
    return here.parent if here.name.lower() == "scripts" else here


ROOT = project_root()
OUT = ROOT / "data" / "data_evaluation"
INDEX_SNAPSHOT = "text_chunks|2026-12-02|1c53c80c577323aa|v3"
CASE_CHUNK = "e25157ee2a78cbf1:R005006"
CASE_DOC = "e25157ee2a78cbf1"
CASE_PATH = "data/data_parsing/해설서, 사례/식품관련법 위반사례_식품안전나라.json"


def read_jsonl(name: str):
    raw = (OUT / name).read_text(encoding="utf-8")
    # 이전 실행에서 literal \\n 시퀀스로 저장된 파일도 복구한다.
    raw = raw.replace("\\n", "\n")
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def write_jsonl(name: str, rows):
    with (OUT / name).open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    search = read_jsonl("search_candidates_v1.jsonl")
    extraction = read_jsonl("extraction_candidates_v1.jsonl")
    model = read_jsonl("model_candidates_v1.jsonl")
    if not search:
        # 이전 실행이 출력 파일을 열어 둔 상태에서 중단된 경우 통합 원장에서 복구한다.
        combined = read_jsonl("evaluation_candidates_v1.jsonl")
        search = [row for row in combined if "query" in row]
    if not search:
        # 구형 5건 파일을 최소 검색 후보 구조로 복구한다.
        legacy = read_jsonl("search_candidates_5.jsonl")
        for index, item in enumerate(legacy, 1):
            source = item["sourceRef"]
            ref = {"pathOrUrl": source.get("sourcePath"), "documentId": source["documentId"],
                   "chunkId": source["chunkId"], "locator": source.get("sourceSpan"), "documentVersion": item.get("version")}
            evidence = {"id": "law:" + source["chunkId"], "kind": item["kind"],
                        "documentTitle": item["documentTitle"], "provision": item.get("provision"),
                        "quote": item["quote"], "version": item.get("version"),
                        "effectiveFrom": item.get("effectiveFrom"), "allowedCodes": item.get("allowedCodes", []),
                        "conditions": item.get("conditions", []), "sourceRef": ref}
            search.append({"id": f"S{index:04d}", "sourceId": source["documentId"], "groupId": "G-legacy-" + str(index),
                "sourceType": "PUBLIC_DOCUMENT", "sourceRef": ref, "reviewStatus": "DRAFT", "labeler": "team3-draft",
                "reviewer": None, "reviewedAt": None, "guidelineVersion": "v2.0", "holdReason": None, "split": "validation",
                "indexSnapshot": INDEX_SNAPSHOT, "query": item["quote"], "queryType": "LAW", "productCategory": None,
                "asOfDate": "2026-12-02", "requiredEvidence": [{"id": evidence["id"], "documentId": source["documentId"],
                    "title": evidence["documentTitle"], "provisionOrLocator": evidence["provision"], "version": evidence["version"],
                    "effectiveFrom": evidence["effectiveFrom"], "quote": evidence["quote"], "sourcePathOrUrl": ref["pathOrUrl"],
                    "relevantChunkIds": [source["chunkId"]], "acceptableChunkIds": [source["chunkId"]]}],
                "supportingEvidence": [], "granularity": "EXACT", "evidenceSnapshot": [evidence]})
    # 검색 파일이 손상되어 구형 5건에서 복구된 경우에도 추가 유형 5건을 복원한다.
    if len(search) < 10:
        for row in model:
            if not row["id"].startswith("M0006") and not row["id"].startswith("M0007") and not row["id"].startswith("M0008") and not row["id"].startswith("M0009") and not row["id"].startswith("M0010"):
                continue
            evidence = row.get("evidenceSnapshot", [None])[0]
            if not evidence:
                continue
            ref = evidence["sourceRef"]
            search.append({"id": "S" + row["id"][1:], "sourceId": row["sourceId"], "groupId": row["groupId"],
                "sourceType": row["sourceType"], "sourceRef": ref, "reviewStatus": "DRAFT", "labeler": "team3-draft",
                "reviewer": None, "reviewedAt": None, "guidelineVersion": "v2.0", "holdReason": None, "split": "validation",
                "indexSnapshot": INDEX_SNAPSHOT, "query": row["text"], "queryType": "LAW", "productCategory": row.get("productCategory"),
                "asOfDate": "2026-12-02", "requiredEvidence": [{"id": evidence["id"], "documentId": ref["documentId"],
                    "title": evidence["documentTitle"], "provisionOrLocator": evidence.get("provision") or ref["locator"],
                    "version": evidence.get("version"), "effectiveFrom": evidence.get("effectiveFrom"), "quote": evidence["quote"],
                    "sourcePathOrUrl": ref["pathOrUrl"], "relevantChunkIds": [ref["chunkId"]], "acceptableChunkIds": [ref["chunkId"]]}],
                "supportingEvidence": [], "granularity": "EXACT", "evidenceSnapshot": [evidence]})

    # Keep the main-index snapshot supplied by the team feedback.
    for rows in (search, extraction, model):
        for row in rows:
            row["indexSnapshot"] = INDEX_SNAPSHOT

    # Replace the placeholder CASE with a real indexed case chunk.
    case_ref = {
        "pathOrUrl": CASE_PATH,
        "documentId": CASE_DOC,
        "chunkId": CASE_CHUNK,
        "locator": "record 5006",
        "documentVersion": None,
    }
    for row in search:
        if row.get("id") == "S0004":
            row["sourceId"] = "case:" + CASE_CHUNK
            row["groupId"] = "G-" + CASE_CHUNK
            row["sourceRef"] = case_ref
            if row.get("requiredEvidence"):
                ev = row["requiredEvidence"][0]
                ev.update({"id": "case:" + CASE_CHUNK, "documentId": CASE_DOC,
                           "title": "Food Safety Korea enforcement case",
                           "provisionOrLocator": "record 5006",
                           "quote": "면역력 강화, 피로회복", "sourcePathOrUrl": CASE_PATH,
                           "relevantChunkIds": [CASE_CHUNK], "acceptableChunkIds": [CASE_CHUNK]})
            if row.get("evidenceSnapshot"):
                row["evidenceSnapshot"][0].update({"id": "case:" + CASE_CHUNK,
                    "documentTitle": "Food Safety Korea enforcement case",
                    "quote": "면역력 강화, 피로회복", "sourceRef": case_ref,
                    "allowedCodes": []})

    # Prevent duplicate records when this entry point is run repeatedly.
    search = list({row["id"]: row for row in search}.values())
    extraction = list({row["id"]: row for row in extraction}.values())
    model = list({row["id"]: row for row in model}.values())

    write_jsonl("search_candidates_v1.jsonl", search)
    write_jsonl("extraction_candidates_v1.jsonl", extraction)
    write_jsonl("model_candidates_v1.jsonl", model)
    write_jsonl("evaluation_candidates_v1.jsonl", search + extraction + model)

    eval_rows = []
    for row in model:
        gold = {"sentenceId": row.get("sentenceId"), "decision": row.get("decision"),
                "violationCode": row.get("violationCode"), "rationale": row.get("rationale"),
                "evidenceIds": row.get("evidenceIds", []), "caseIds": row.get("caseIds", [])}
        eval_rows.append({"id": row["id"], "split": row.get("split", "validation"),
                          "promptProfile": "pilot-oracle", "input": row.get("text", ""),
                          "completion": [{"role": "assistant", "content": json.dumps(gold, ensure_ascii=False)}],
                          "gold": gold})
    write_jsonl("eval-oracle.jsonl", eval_rows)
    write_jsonl("eval-retrieved.jsonl", eval_rows)

    law_files = list((ROOT / "data" / "data_parsing").rglob("식품등의표시광고에관한법률_본문.json"))
    law_hash = sha256(law_files[0]) if law_files else "SOURCE_SHA256_MISSING"
    manifest = {
        "dataset": "model_pilot_v1",
        "status": "PILOT_CHECK_ONLY",
        "officialScoreAllowed": False,
        "generatedAt": "2026-12-02",
        "guidelineVersion": "v2.0",
        "indexSnapshot": INDEX_SNAPSHOT,
        "policyVersion": "식품 등의 표시·광고에 관한 법률|2025-09-19|" + law_hash,
        "counts": {"search": len(search), "extraction": len(extraction), "model": len(model)},
        "caseChunkId": CASE_CHUNK,
        "addedCodes": ["5-카", "7-가", "5-다"],
        "note": "Pilot files only; independent review is required before official scoring.",
    }
    (OUT / "gold_manifest_v1.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("prepared pilot files in", OUT.resolve())


if __name__ == "__main__":
    main()

