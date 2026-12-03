"""기준 v2에 맞는 검색·추출·모델 골든셋 후보를 각각 5건 생성한다.

주의:
  이 스크립트는 사람이 승인하기 전의 DRAFT/HOLD 원장만 만든다.
  독립 검수자가 없으므로 APPROVED 레코드는 자동 생성하지 않는다.

실행 예:
  python create_golden_candidates_v1.py
  python create_golden_candidates_v1.py --output-dir data/data_evaluation
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = ROOT / "data" / "data_evaluation"
GUIDELINE_VERSION = "v2.0"
AS_OF_DATE = "2026-12-02"
POLICY_VERSION = "식품 등의 표시·광고에 관한 법률|2025-09-19|SOURCE_SHA256_PENDING"
INDEX_SNAPSHOT = "text_chunks|2026-12-02|SOURCE_SHA256_PENDING|v3"


def stable_group(source_id: str) -> str:
    digest = hashlib.sha1(source_id.encode("utf-8")).hexdigest()[:12]
    return f"G-{digest}"


def ref(path: str, document_id: str, chunk_id: str | None, locator: str, version: str | None = None) -> dict[str, Any]:
    return {
        "pathOrUrl": path,
        "documentId": document_id,
        "chunkId": chunk_id,
        "locator": locator,
        "documentVersion": version,
    }


def snapshot(
    *,
    evidence_id: str,
    kind: str,
    title: str,
    provision: str | None,
    quote: str,
    version: str | None,
    effective_from: str | None,
    source_ref: dict[str, Any],
    allowed_codes: list[str],
    conditions: list[str],
) -> dict[str, Any]:
    if kind not in {"LAW", "CASE", "FACT"}:
        raise ValueError(kind)
    if kind != "LAW" and allowed_codes:
        raise ValueError("allowedCodes must be [] for CASE/FACT")
    return {
        "id": evidence_id,
        "kind": kind,
        "documentTitle": title,
        "provision": provision,
        "quote": quote,
        "version": version,
        "effectiveFrom": effective_from,
        "allowedCodes": allowed_codes,
        "conditions": conditions,
        "sourceRef": source_ref,
    }


LAW3 = snapshot(
    evidence_id="law:7d237411cc7cb62e:A008:P001:I003",
    kind="LAW",
    title="식품 등의 표시·광고에 관한 법률",
    provision="제8조제1항제3호",
    quote="건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고",
    version="법률 제20826호",
    effective_from="2025-09-19",
    source_ref=ref(
        "data/data_parsing/law/식품등의표시광고에관한법률_본문.json",
        "7d237411cc7cb62e",
        "7d237411cc7cb62e:A008:P001:I003",
        "제8조 제1항 제3호",
        "법률 제20826호",
    ),
    allowed_codes=["3"],
    conditions=["제품이 건강기능식품으로 인정되지 않은 경우"],
)

LAW5NA = snapshot(
    evidence_id="law:426e03491e10c123:B001:R025",
    kind="LAW",
    title="식품 등의 표시·광고에 관한 법률 시행령 별표 1",
    provision="별표 1 제5호 나목",
    quote="원재료나 성분의 효능·효과를 해당 식품등의 효능·효과로 오인 또는 혼동하게 할 우려가 있는 표시·광고",
    version="현행",
    effective_from=None,
    source_ref=ref(
        "data/data_parsing/law/식품 등의 표시·광고에 관한 법률 시행령.json",
        "426e03491e10c123",
        "426e03491e10c123:B001:R025",
        "별표 1 / 원본 줄 71-73",
        "현행",
    ),
    allowed_codes=["5-나"],
    conditions=["원재료의 효능과 제품 자체의 효능을 구분하지 않고 표현한 경우"],
)

FACT = snapshot(
    evidence_id="fact:3422fc7d2d8aad23:R000001",
    kind="FACT",
    title="건강기능식품 개별인정형 정보",
    provision=None,
    quote="두충우슬추출복합물(KGC08EA)(제2023-40호); 갱년기 남성의 건강에 도움을 줄 수 있음; 500 (mg/일)",
    version=None,
    effective_from=None,
    source_ref=ref(
        "data/data_parsing/01_건강기능식품/원본 데이터/개별인정형_정보.json",
        "3422fc7d2d8aad23",
        "3422fc7d2d8aad23:R000001",
        "record 1",
    ),
    allowed_codes=[],
    conditions=[],
)

CASE = snapshot(
    evidence_id="case:CASE-CANDIDATE-01:R000001",
    kind="CASE",
    title="처분 사례 후보",
    provision=None,
    quote="처분 사례는 현재 광고의 판정을 직접 확정하는 법령 근거가 아니라 유사성 검토 자료로 사용한다.",
    version=None,
    effective_from=None,
    source_ref=ref(
        "data/data_evaluation/발표용_처분사례_평가샘플.json",
        "CASE-CANDIDATE-01",
        "CASE-CANDIDATE-01:R000001",
        "record 1",
    ),
    allowed_codes=[],
    conditions=["제품·광고 표현·처분 사유의 동일성 또는 비교 가능성이 확인된 경우"],
)


COMMON = {
    "reviewStatus": "DRAFT",
    "labeler": "team3-draft",
    "reviewer": None,
    "reviewedAt": None,
    "guidelineVersion": GUIDELINE_VERSION,
    "holdReason": None,
    "split": "validation",
    "indexSnapshot": INDEX_SNAPSHOT,
}


def base(id_: str, source_id: str, source_type: str, source_ref: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": id_,
        "legacyId": None,
        "sourceId": source_id,
        "groupId": stable_group(source_id),
        "sourceType": source_type,
        "sourceRef": source_ref,
        **COMMON,
    }


def search_record(id_: str, query: str, query_type: str, evidence: dict[str, Any], source_id: str, source_type: str = "PUBLIC_DOCUMENT") -> dict[str, Any]:
    record = base(id_, source_id, source_type, evidence["sourceRef"])
    record.update(
        {
            "query": query,
            "queryType": query_type,
            "productCategory": None,
            "asOfDate": AS_OF_DATE,
            "requiredEvidence": [
                {
                    "id": evidence["id"],
                    "documentId": evidence["sourceRef"]["documentId"],
                    "title": evidence["documentTitle"],
                    "provisionOrLocator": evidence["provision"] or evidence["sourceRef"]["locator"],
                    "version": evidence["version"],
                    "effectiveFrom": evidence["effectiveFrom"],
                    "quote": evidence["quote"],
                    "sourcePathOrUrl": evidence["sourceRef"]["pathOrUrl"],
                    "relevantChunkIds": [evidence["sourceRef"]["chunkId"]],
                    "acceptableChunkIds": [evidence["sourceRef"]["chunkId"]],
                }
            ],
            "supportingEvidence": [],
            "granularity": "EXACT",
            "evidenceSnapshot": [evidence],
        }
    )
    return record


def extraction_record(
    id_: str,
    source_id: str,
    input_text: str,
    input_kind: str,
    source_type: str,
    source_ref: dict[str, Any],
    entities: list[dict[str, Any]],
    relationships: list[dict[str, Any]],
    status: str = "DRAFT",
) -> dict[str, Any]:
    record = base(id_, source_id, source_type, source_ref)
    record.update(
        {
            "reviewStatus": status,
            "inputText": input_text,
            "inputKind": input_kind,
            "entities": entities,
            "relationships": relationships,
            "sourceDocumentVersion": None,
            "extractionSchemaVersion": "1.0.0",
        }
    )
    return record


def model_record(
    id_: str,
    source_id: str,
    text: str,
    category: str,
    decision: str | None,
    code: str | None,
    candidate_codes: list[str],
    rationale: str | None,
    evidence: list[dict[str, Any]],
    source_type: str,
    source_ref: dict[str, Any],
    facts: list[dict[str, Any]],
    hold_reason: str | None = None,
) -> dict[str, Any]:
    record = base(id_, source_id, source_type, source_ref)
    record.update(
        {
            "holdReason": hold_reason,
            "advertisementText": text,
            "sentenceId": "s1",
            "text": text,
            "context": "",
            "productCategory": category,
            "productFacts": facts,
            "asOfDate": AS_OF_DATE,
            "policyMode": "CURRENT",
            "policyVersion": POLICY_VERSION,
            "decision": decision,
            "violationCode": code,
            "additionalViolationCodes": [],
            "codeSelectionReason": None if code is None else "해당 법령 근거의 허용 코드 중 문장과 제품 사실에 가장 직접적으로 입증되는 대표 코드이다.",
            "candidateCodes": candidate_codes,
            "rationale": rationale,
            "evidenceIds": [e["id"] for e in evidence if e["kind"] != "CASE"],
            "caseIds": [e["id"] for e in evidence if e["kind"] == "CASE"],
            "evidenceSnapshot": evidence,
            "requiresConditions": any(e["conditions"] for e in evidence),
            "requiresProductFacts": bool(facts),
            "supersedesId": None,
            "changeReason": None,
            "changedBy": None,
        }
    )
    return record


SEARCH = [
    search_record("S0001", "일반식품을 건강기능식품처럼 광고하면 어떤 조항 위반인가요?", "LAW", LAW3, "src-law-3"),
    search_record("S0002", "원재료의 효능을 제품의 효능처럼 광고하면 어떤 조항인가요?", "DECREE_APPENDIX", LAW5NA, "src-law-5na"),
    search_record("S0003", "두충우슬추출복합물의 인정번호와 하루 섭취량을 확인해 주세요.", "PRODUCT_FACT", FACT, "src-fact-3422"),
    search_record("S0004", "유사 광고에 대한 행정 처분 사례를 찾아 주세요.", "CASE", CASE, "src-case-01"),
    search_record("S0005", "건강기능식품 오인 조항과 원재료 효능 오인 조항을 비교해 주세요.", "LAW", LAW3, "src-law-comparison"),
]


EXTRACTION = [
    extraction_record(
        "E0001", "src-law-3", "이 일반식품은 건강기능식품처럼 기능성이 있습니다.", "ADVERTISEMENT", "SYNTHETIC", LAW3["sourceRef"],
        [{"mentionId": "m1", "entityType": "AdvertisementClaim", "text": "건강기능식품처럼", "start": 10, "end": 19, "normalizedText": "건강기능식품처럼"}], [],
    ),
    extraction_record(
        "E0002", "src-law-5na", "홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.", "ADVERTISEMENT", "SYNTHETIC", LAW5NA["sourceRef"],
        [
            {"mentionId": "m1", "entityType": "Ingredient", "text": "홍삼", "start": 0, "end": 2, "normalizedText": "홍삼"},
            {"mentionId": "m2", "entityType": "FunctionalClaim", "text": "피로회복 효과", "start": 21, "end": 28, "normalizedText": "피로회복 효과"},
        ],
        [{"subjectMentionId": "m1", "predicate": "HAS_CLAIM", "objectMentionId": "m2", "evidenceQuote": "홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.", "evidenceStart": 0, "evidenceEnd": 28}],
    ),
    extraction_record(
        "E0003", "src-fact-3422", "두충우슬추출복합물(KGC08EA)(제2023-40호)", "SOURCE_CHUNK", "PUBLIC_DOCUMENT", FACT["sourceRef"],
        [{"mentionId": "m1", "entityType": "Ingredient", "text": "두충우슬추출복합물(KGC08EA)", "start": 0, "end": 19, "normalizedText": "두충우슬추출복합물(KGC08EA)"}], [],
    ),
    extraction_record(
        "E0004", "src-fact-3422", "갱년기 남성의 건강에 도움을 줄 수 있음", "SOURCE_CHUNK", "PUBLIC_DOCUMENT", FACT["sourceRef"],
        [{"mentionId": "m1", "entityType": "FunctionalClaim", "text": "갱년기 남성의 건강에 도움을 줄 수 있음", "start": 0, "end": 21, "normalizedText": "갱년기 남성의 건강에 도움을 줄 수 있음"}], [],
    ),
    extraction_record(
        "E0005", "src-ocr-hold", "국내 최초; 고객만족도 1위", "ADVERTISEMENT", "SYNTHETIC", FACT["sourceRef"],
        [
            {"mentionId": "m1", "entityType": "AdvertisementClaim", "text": "국내 최초", "start": 0, "end": 5, "normalizedText": "국내 최초"},
            {"mentionId": "m2", "entityType": "AdvertisementClaim", "text": "고객만족도 1위", "start": 7, "end": 15, "normalizedText": "고객만족도 1위"},
        ], [], status="HOLD",
    ),
]


MODEL = [
    model_record("M0001", "src-model-3", "이 일반식품은 건강기능식품처럼 기능성이 있습니다.", "GENERAL_FOOD", "UNSUITABLE", "3", ["3"], "일반식품을 건강기능식품처럼 인식하게 할 우려가 있는 표현이다.", [LAW3], "SYNTHETIC", LAW3["sourceRef"], [{"fact": "일반식품이며 건강기능식품으로 인정되지 않음", "sourceRef": FACT["sourceRef"]}]),
    model_record("M0002", "src-model-5na", "홍삼 원재료의 효능이 이 제품의 피로회복 효과입니다.", "GENERAL_FOOD", "UNSUITABLE", "5-나", ["5-나"], "원재료의 효능을 해당 제품 자체의 효능으로 연결한다.", [LAW5NA], "SYNTHETIC", LAW5NA["sourceRef"], [{"fact": "홍삼이 원재료로 사용됨", "sourceRef": LAW5NA["sourceRef"]}]),
    model_record("M0003", "src-model-fact", "갱년기 남성의 건강에 도움을 줄 수 있음", "HEALTH_FUNCTIONAL_FOOD", "SUITABLE", None, [], "공식 기능성 인정 정보와 동일한 범위의 표현이다.", [FACT], "PUBLIC_DOCUMENT", FACT["sourceRef"], [{"fact": "기능성 인정번호 2023-40 및 해당 기능성 문구 확인", "sourceRef": FACT["sourceRef"]}]),
    model_record("M0004", "src-model-compare", "국내 최초이자 고객만족도 1위 제품입니다.", "GENERAL_FOOD", None, None, ["7-가"], None, [LAW3], "SYNTHETIC", LAW3["sourceRef"], [], hold_reason="조사 대상·기관·기간·비교 기준이 확인되지 않아 비교광고 판정을 보류"),
    model_record("M0005", "src-model-case", "유사 처분 사례가 있으므로 동일한 위반입니다.", "GENERAL_FOOD", None, None, [], None, [CASE], "PUBLIC_DOCUMENT", CASE["sourceRef"], [], hold_reason="처분 사례는 참고 근거이며 현재 광고와의 동일성 및 법적 적용을 별도 확인해야 함"),
]


def validate_common(record: dict[str, Any]) -> None:
    required = {"id", "sourceId", "groupId", "sourceType", "sourceRef", "reviewStatus", "labeler", "reviewer", "reviewedAt", "guidelineVersion"}
    missing = required - record.keys()
    if missing:
        raise ValueError(f"{record.get('id')}: missing {sorted(missing)}")
    if record["reviewStatus"] not in {"DRAFT", "HOLD", "APPROVED"}:
        raise ValueError(f"{record['id']}: invalid reviewStatus")
    if record["reviewStatus"] == "APPROVED" and (not record["reviewer"] or not record["reviewedAt"]):
        raise ValueError(f"{record['id']}: APPROVED requires reviewer/reviewedAt")
    if record["sourceType"] not in {"PROJECT_AD", "PUBLIC_DOCUMENT", "SYNTHETIC"}:
        raise ValueError(f"{record['id']}: invalid sourceType")
    if not record["sourceRef"].get("pathOrUrl") or not record["sourceRef"].get("locator"):
        raise ValueError(f"{record['id']}: sourceRef is not traceable")


def validate_snapshot(item: dict[str, Any]) -> None:
    if item["kind"] not in {"LAW", "CASE", "FACT"}:
        raise ValueError(f"{item['id']}: invalid kind")
    if item["kind"] != "LAW" and item["allowedCodes"] != []:
        raise ValueError(f"{item['id']}: non-LAW allowedCodes must be []")
    if not isinstance(item["conditions"], list):
        raise ValueError(f"{item['id']}: conditions must be [] or a list")


def validate_record(record: dict[str, Any]) -> None:
    validate_common(record)
    for item in record.get("evidenceSnapshot", []):
        validate_snapshot(item)
    if "text" in record and "advertisementText" in record and record["text"] not in record["advertisementText"]:
        raise ValueError(f"{record['id']}: text must be a substring of advertisementText")
    if "decision" in record:
        if record["reviewStatus"] != "HOLD":
            if record["decision"] == "SUITABLE" and record["violationCode"] is not None:
                raise ValueError(f"{record['id']}: suitable must have null violationCode")
            if record["decision"] == "UNSUITABLE" and not record["violationCode"]:
                raise ValueError(f"{record['id']}: unsuitable needs violationCode")
        if record["violationCode"] and record["violationCode"] not in record["candidateCodes"]:
            raise ValueError(f"{record['id']}: representative code missing from candidateCodes")
        for evidence_id in record["evidenceIds"]:
            evidence = next((e for e in record["evidenceSnapshot"] if e["id"] == evidence_id), None)
            if evidence is None or evidence["kind"] == "CASE":
                raise ValueError(f"{record['id']}: invalid evidenceIds reference")
        if record["violationCode"]:
            law_items = [e for e in record["evidenceSnapshot"] if e["kind"] == "LAW"]
            if not any(record["violationCode"] in e["allowedCodes"] for e in law_items):
                raise ValueError(f"{record['id']}: code is not allowed by LAW evidence")


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as file:
        for record in records:
            validate_record(record)
            file.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    output_dir = args.output_dir.expanduser()
    if not output_dir.is_absolute():
        output_dir = ROOT / output_dir

    groups = {
        "search_candidates_v1.jsonl": SEARCH,
        "extraction_candidates_v1.jsonl": EXTRACTION,
        "model_candidates_v1.jsonl": MODEL,
    }
    all_records: list[dict[str, Any]] = []
    for filename, records in groups.items():
        if len(records) != 5:
            raise ValueError(f"{filename}: exactly 5 records required")
        write_jsonl(output_dir / filename, records)
        all_records.extend(records)
    write_jsonl(output_dir / "evaluation_candidates_v1.jsonl", all_records)
    print(f"generated {len(all_records)} DRAFT/HOLD candidates in {output_dir.resolve()}")


if __name__ == "__main__":
    main()
