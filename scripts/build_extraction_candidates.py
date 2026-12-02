"""추출 골든셋 후보(extraction_candidates_v1.jsonl)를 공통 라벨링 기준 v1 §4 형식으로 만든다.

입력: 정답 초안(라벨 작성용 간이 형식) data/data_evaluation/extraction_eval/gold_labels_draft.json
      + 표본 청크 data/data_evaluation/extraction_eval/sample_chunks.jsonl
출력: data/data_evaluation/extraction_candidates_v1.jsonl (reviewStatus = DRAFT | HOLD, 사람 검수 전)

변환 규칙
- inputText = 표본 청크 text 그대로(inputKind=SOURCE_CHUNK). 오프셋은 0부터, 끝 미포함. inputText[start:end] == text.
- mention 의 원문 스팬을 찾지 못하는 개체(법령 조문 번호·소속 법령명처럼 청크 메타데이터에서 오는 개체, 사례 청크 자체인 Case)는
  start/end=null, spanSource="SOURCE_REF" 로 표시한다. 라벨링 기준 v2 §4.1-7(팀 결정 2026-12-02). 본문 조항 인용은 §4.1-6에 따라 LegalDocument + LegalProvision + PART_OF.
- 관계 근거: 두 끝점이 모두 원문 스팬이면 두 스팬을 덮는 구간, 하나만 있으면 그 스팬, 둘 다 메타데이터면 입력 앞 300자.
- OCR 손상 청크(사례집 fc1959b68d6d1e90)는 기준 v1 §4-5 에 따라 HOLD(스팬만 후보, 관계·분류 보류).
- sourceRef: pathOrUrl·locator 필수, documentId·chunkId·documentVersion 은 없으면 null.
- 라벨 변경 추적 필드 supersedesId·changeReason·changedBy 를 둔다(최초 작성은 null).
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_extraction import common as C  # noqa: E402
from src.data_extraction import source_meta as SM  # noqa: E402

EVAL_DIR = ROOT / "data" / "data_evaluation" / "extraction_eval"
OUT = ROOT / "data" / "data_evaluation" / "extraction_candidates_v1.jsonl"
GUIDELINE_VERSION = "v1"
OCR_HOLD_DOCS = {"fc1959b68d6d1e90"}
EVIDENCE_HEAD = 300


def _registry() -> dict[str, dict]:
    with (ROOT / "data" / "document_registry.csv").open(encoding="utf-8-sig", newline="") as fh:
        return {r["document_id"]: r for r in csv.DictReader(fh)}


def locator(chunk: dict) -> str:
    if chunk.get("source_span"):
        return str(chunk["source_span"])
    parts = [f"{k}={chunk[k]}" for k in ("article", "paragraph", "item", "subitem") if chunk.get(k) is not None]
    tail = chunk["chunk_id"].split(":", 1)[1] if ":" in chunk["chunk_id"] else chunk["chunk_id"]
    return f"{chunk.get('chunk_type')} {tail}" + (f" ({', '.join(parts)})" if parts else "")


def find_span(text: str, mention: str) -> tuple[str, int | None, int | None, str]:
    """('|' 대체 표기 중) 원문에 있는 첫 표기의 스팬. 반환 (text, start, end, normalizedText)."""
    alts = [m for m in mention.split("|") if m]
    normalized = alts[0] if alts else mention
    for alt in alts:
        i = text.find(alt)
        if i >= 0:
            return alt, i, i + len(alt), normalized
    for alt in alts:  # 원문 줄바꿈·공백이 표현 사이에 끼어 있는 경우(PDF 추출 텍스트)
        chars = [re.escape(ch) for ch in alt if not ch.isspace()]
        m = re.search(r"\s*".join(chars), text) if chars else None
        if m:
            return m.group(0), m.start(), m.end(), normalized
    return normalized, None, None, normalized


def build() -> list[dict]:
    gold = json.loads((EVAL_DIR / "gold_labels_draft.json").read_text(encoding="utf-8"))
    chunks = {json.loads(l)["chunk_id"]: json.loads(l)
              for l in (EVAL_DIR / "sample_chunks.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    reg = _registry()
    out = []
    for n, g in enumerate(gold["chunks"], start=1):
        chunk = chunks[g["chunk_id"]]
        text = chunk.get("text") or ""
        doc_id = chunk["document_id"]
        meta = SM.for_document(doc_id)
        version = meta.get("notice_no") or (reg.get(doc_id, {}).get("version") or None)
        path = chunk.get("source_path") or reg.get(doc_id, {}).get("source_path") or None
        loc = locator(chunk)
        entities, key_to_mid = [], {}
        for k, (etype, mention) in enumerate(g["entities"], start=1):
            mid = f"m{k}"
            if mention == "*":
                span_text, s, e, normalized = (chunk["chunk_id"], None, None, chunk["chunk_id"])
            else:
                span_text, s, e, normalized = find_span(text, mention)
            entities.append({"mentionId": mid, "entityType": etype, "text": span_text, "start": s, "end": e,
                             "normalizedText": normalized, "spanSource": "TEXT" if s is not None else "SOURCE_REF"})
            key_to_mid[(etype, mention)] = mid
        rels = []
        for st, sm, pred, ot, om in g["relationships"]:
            sid, oid = key_to_mid[(st, sm)], key_to_mid[(ot, om)]
            spans = [(x["start"], x["end"]) for x in entities if x["mentionId"] in (sid, oid) and x["start"] is not None]
            if spans:
                es, ee = min(a for a, _ in spans), max(b for _, b in spans)
            else:
                es, ee = 0, min(len(text), EVIDENCE_HEAD)
            rels.append({"subjectMentionId": sid, "predicate": pred, "objectMentionId": oid,
                         "evidenceQuote": text[es:ee], "evidenceStart": es, "evidenceEnd": ee})
        hold = doc_id in OCR_HOLD_DOCS
        record = {
            "id": f"E{n:04d}",
            "legacyId": None,
            "sourceId": f"{doc_id}#{loc}",
            "groupId": f"G-{doc_id}",
            "sourceType": "PUBLIC_DOCUMENT",
            "sourceRef": {"pathOrUrl": path or f"document_registry:{doc_id}", "documentId": doc_id,
                          "chunkId": chunk["chunk_id"], "locator": loc, "documentVersion": version},
            "inputKind": "SOURCE_CHUNK",
            "inputText": text,
            "entities": entities,
            "relationships": rels,
            "sourceDocumentVersion": version,
            "extractionSchemaVersion": C.SCHEMA_VERSION,
            "route": g["route"],
            "reviewStatus": "HOLD" if hold else "DRAFT",
            "holdReason": ("OCR 손상 사례집 캡션. 문자열 스팬은 후보로 두되, 표현의 맥락·사례-표현 관계는 원본 PDF 대조 후 확정 필요(기준 v1 §4-5)."
                           if hold else None),
            "labeler": gold.get("drafted_by"),
            "reviewer": None,
            "reviewedAt": None,
            "guidelineVersion": GUIDELINE_VERSION,
            "supersedesId": None,
            "changeReason": None,
            "changedBy": None,
            "notes": g.get("notes"),
        }
        out.append(record)
    return out


def validate(records: list[dict]) -> list[str]:
    errs = []
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        errs.append("id 중복")
    for r in records:
        if not r["sourceRef"]["pathOrUrl"] or not r["sourceRef"]["locator"]:
            errs.append(f"{r['id']}: sourceRef.pathOrUrl/locator 필수")
        mids = {e["mentionId"] for e in r["entities"]}
        for e in r["entities"]:
            if e["start"] is not None and r["inputText"][e["start"]:e["end"]] != e["text"]:
                errs.append(f"{r['id']}/{e['mentionId']}: 오프셋 불일치")
            if e["entityType"] not in C.ENTITY_TYPES:
                errs.append(f"{r['id']}/{e['mentionId']}: 개체 유형 {e['entityType']} 미지원")
        types = {e["mentionId"]: e["entityType"] for e in r["entities"]}
        for x in r["relationships"]:
            if x["subjectMentionId"] not in mids or x["objectMentionId"] not in mids:
                errs.append(f"{r['id']}: 관계 끝점 mentionId 없음")
            elif not C.endpoint_ok(x["predicate"], types[x["subjectMentionId"]], types[x["objectMentionId"]]):
                errs.append(f"{r['id']}: {x['predicate']} 방향·타입 위반")
            if r["inputText"][x["evidenceStart"]:x["evidenceEnd"]] != x["evidenceQuote"]:
                errs.append(f"{r['id']}: 관계 근거 오프셋 불일치")
        if r["reviewStatus"] == "HOLD" and not r["holdReason"]:
            errs.append(f"{r['id']}: HOLD 에 holdReason 없음")
    return errs


def main() -> None:
    records = build()
    errs = validate(records)
    if errs:
        raise SystemExit("\n".join(errs))
    with OUT.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    span = Counter(e["spanSource"] for r in records for e in r["entities"])
    print(json.dumps({"out": str(OUT.relative_to(ROOT)), "records": len(records),
                      "reviewStatus": Counter(r["reviewStatus"] for r in records),
                      "entities": sum(len(r["entities"]) for r in records),
                      "relationships": sum(len(r["relationships"]) for r in records),
                      "spanSource": span}, ensure_ascii=False))


if __name__ == "__main__":
    main()
