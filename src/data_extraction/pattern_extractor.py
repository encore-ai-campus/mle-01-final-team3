"""사례집 OCR 캡션에서 광고 위반 표현을 규칙으로 추출하는 프로토타입.

대상: 20220406 온라인 부당광고 사례집(document_id=fc1959b68d6d1e90) 같은,
광고 스크린샷 + "[주어] '표현' 등으로 (표방하는)? 광고" 캡션으로 구성된 OCR 문서.

설계 원칙(docs/지식그래프/개체_관계_추출_JSON_설계_v1.0.md, R1/R2 가이드 반영):
- 결정론 규칙 경로. LLM 미사용. extraction_method = "keyword_search".
- 원본 OCR 텍스트는 보존하고, 여기서는 '추출 입력 선택'만 한다(삭제 아님).
- OCR 불확실성 때문에 결과는 확정이 아니라 후보다:
  entity.extraction_status = "uncertain", review_status = "pending",
  relationship.relationship_status = "system_candidate".
- 근거(evidence)에 document_id/chunk_id/source_span을 끝까지 보존(R1).
- 광고 이미지 속 장식 텍스트는 캡션 패턴에 안 맞아 자연히 제외된다.

출력은 data/data_extraction/extraction_result.schema.json 의 부분집합을 지향한다
(이 프로토타입은 AdvertisementClaim + Case + CONTAINS_EXPRESSION 만 생성).
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

try:
    from . import normalization as N
except ImportError:  # direct script invocation
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from src.data_extraction import normalization as N

# 캡션 주어 토큰(해당 청크가 "광고 사례 캡션"임을 보강하는 신호)
SUBJECTS = ("식품등을", "건강기능식품을", "일반식품을", "제품을", "건강기능식품이", "식품을")
FRAME_TAIL = ("등으로", "광고")  # 프레임 표지
SMART_QUOTES = {"‘": "'", "’": "'", "‛": "'", "`": "'", "´": "'"}

# 균형 따옴표: '표현'. 내용이 공백으로 시작·끝나면 닫는 따옴표와 다음 여는 따옴표 사이(', ' · ' 체험기 ▶ ')이므로
# 표현이 아니다 → 내용 양끝은 공백이 아니어야 한다(그래야 다음 '표현'의 여는 따옴표를 먹지 않는다).
RE_BALANCED = re.compile(r"'([^'\s](?:[^'\n]{0,28}[^'\s])?)'")
# PDF 줄바꿈이 표현 중간에 낀 균형 따옴표('카리토\n포텐', '중성\n지방'). 서로 다른 따옴표 사이를 잇지 않도록
# 양쪽 조각을 공백 없는 짧은 낱말(한글·영숫자·가운뎃점·하이픈 10자 이하)로 제한하고, 공백 한 칸으로 잇는다.
RE_BALANCED_WRAPPED = re.compile(r"'([가-힣A-Za-z0-9·\-]{1,10}\n[가-힣A-Za-z0-9·\-]{1,10})'")
HAS_WORD_RE = re.compile(r"[가-힣A-Za-z0-9]")
# 반쪽 따옴표(OCR이 한쪽을 날린 경우): 표현'  또는  '표현
RE_TRAILING = re.compile(r"(?<!')([가-힣A-Za-z0-9·\-]{2,20})'")
RE_LEADING = re.compile(r"'([가-힣A-Za-z0-9·\-]{2,20})(?!')")

# 캡션이 아닌 광고 본문 토큰을 거르는 최소 가드(가격/배송/용량 등)
NOISE_RE = re.compile(r"(원$|배송|할인|캡슐|\d+g$|무료|쿠폰|적립)")
# 반쪽 따옴표에서만 흔히 새는 일반어·프레임어(단독으로는 광고 표현이 아님)
GENERIC_STOP = {
    "예방", "개선", "성장", "효과", "완화", "증진", "도움", "치료", "건강", "감소",
    "증대", "향상", "강화", "최고", "최상", "표시", "방송", "간식", "식품", "주스",
    "등으로", "으로", "건강기능식품", "기능식품", "과대광고", "상품상세", "의료기기",
}
HALF_MIN_LEN = 3  # 반쪽 따옴표는 3자 이상만(2자 파편 억제; 균형 2자는 신뢰)


def _normalize(text: str) -> str:
    for src, dst in SMART_QUOTES.items():
        text = text.replace(src, dst)
    return text


def _clean(expr: str) -> str:
    expr = re.sub(r"\s*\n\s*", " ", expr).strip(" '·")
    if not expr or not HAS_WORD_RE.search(expr) or NOISE_RE.search(expr):
        return ""
    return expr


def extract_expressions(text: str) -> list[dict]:
    """청크 텍스트에서 광고 표현 후보를 뽑는다. 균형 따옴표 우선, 반쪽은 보강 후 정제.

    반쪽 따옴표 정제(정밀도 보정):
      - 3자 미만 제외, 일반어 제외
      - 같은 청크의 다른(더 긴) 표현의 '부분문자열'이면 제외
        → OCR이 쪼갠 파편(총명탕→총명/명탕, 다이어트→다이어/이어트)을 제거
    """
    text = _normalize(text)
    balanced = [e for e in (_clean(m) for m in RE_BALANCED.findall(text) + RE_BALANCED_WRAPPED.findall(text)) if e]

    half: list[str] = []
    if any(tok in text for tok in FRAME_TAIL):
        for rx in (RE_TRAILING, RE_LEADING):
            half.extend(e for e in (_clean(m) for m in rx.findall(text)) if e)

    result: dict[str, str] = {}
    for e in balanced:  # 균형은 2자도 신뢰
        result.setdefault(e, "balanced")

    all_exprs = set(balanced) | set(half)
    for e in half:
        if e in result or len(e) < HALF_MIN_LEN or e in GENERIC_STOP:
            continue
        # 다른 더 긴 표현의 부분문자열이면 파편으로 보고 버린다
        if any(e != other and e in other for other in all_exprs):
            continue
        result[e] = "half"

    return [{"expression": k, "quote_kind": v} for k, v in result.items()]


def classify_chunk(text: str, expressions: list[dict]) -> dict:
    """캡션 신뢰 수준을 분류한다."""
    text = _normalize(text)
    has_subject = any(s in text for s in SUBJECTS)
    has_frame = all(t in text for t in FRAME_TAIL)
    has_balanced = any(e["quote_kind"] == "balanced" for e in expressions)
    if has_subject and has_frame and has_balanced:
        tier = "full_caption"
    elif has_frame and expressions:
        tier = "frame_caption"
    elif expressions:
        tier = "quote_only"
    else:
        tier = "no_pattern"
    return {"tier": tier, "has_subject": has_subject, "has_frame": has_frame}


def _source_ref(chunk: dict) -> dict:
    return {
        "document_id": chunk["document_id"],
        "chunk_id": chunk["chunk_id"],
        "chunk_type": chunk.get("chunk_type", "case"),
        "source_path": chunk.get("source_path"),
        "source_page": chunk.get("source_page"),
        "source_span": chunk.get("source_span"),
    }


def extract_from_chunk(chunk: dict) -> dict | None:
    """단일 청크 → 추출 결과(없으면 None). 스키마의 부분집합."""
    text = chunk.get("text", "")
    expressions = extract_expressions(text)
    if not expressions:
        return None  # 패턴 없음 → 노이즈로 간주, 추출 대상 아님
    cls = classify_chunk(text, expressions)
    src = _source_ref(chunk)
    cid = chunk["chunk_id"]

    case_id = N.canonical_id("Case", source_scope_key=N.source_scope_key(
        src["document_id"], cid, "case"))[0]
    case_entity = {
        "entity_id": case_id,
        "entity_type": "Case",
        "mention": f"사례집 캡션 청크 {cid}",
        "normalized_value": None,
        "official_id": None,
        "attributes": {"case_identity_basis": "source_chunk", "caption_tier": cls["tier"]},
        "extraction_status": "source_confirmed",
        "review_status": "not_reviewed",
        "evidence": [{"source": src, "quote": text, "evidence_type": "direct_text",
                      "supports": "entity_mention"}],
    }

    entities = [case_entity]
    relationships = []
    for idx, exp in enumerate(expressions, start=1):
        claim_id = N.canonical_id("AdvertisementClaim", source_scope_key=N.source_scope_key(
            src["document_id"], cid, f"advertisement-claim:{idx:02d}"))[0]
        entities.append({
            "entity_id": claim_id,
            "entity_type": "AdvertisementClaim",
            "mention": exp["expression"],
            "normalized_value": exp["expression"],
            "official_id": None,
            "attributes": {"quote_kind": exp["quote_kind"], "ocr_quality": "manual_review_required"},
            "extraction_status": "uncertain",
            "review_status": "pending",
            "evidence": [{"source": src, "quote": exp["expression"],
                          "evidence_type": "direct_text", "supports": "entity_mention"}],
        })
        relationships.append({
            "relationship_id": f"rel:contains-expression:{cid}:{idx:02d}",
            "subject_id": case_id,
            "predicate": "CONTAINS_EXPRESSION",
            "object_id": claim_id,
            "relationship_status": "system_candidate",
            "evidence_type": "direct_text",
            "extraction_method": "keyword_search",
            "review_status": "pending",
            "confidence": 0.9 if exp["quote_kind"] == "balanced" else 0.6,
            "evidence": [{"source": src, "quote": exp["expression"],
                          "evidence_type": "direct_text", "supports": "candidate_generation"}],
        })

    from . import claim_classification as CC
    CC.attach(entities, relationships, case_id,
              [e["entity_id"] for e in entities if e["entity_type"] == "AdvertisementClaim"],
              src, CC.classifications(text, headings=True))

    return {
        "schema_version": "0.1.0",
        "extraction_id": f"ex-pattern-{cid}",
        "source": src,
        "relationship_result": "found",
        "entities": entities,
        "relationships": relationships,
        "notes": [
            "규칙(키워드) 기반 캡션 추출 프로토타입 결과. OCR 캡션에서 광고 표현을 후보로 추출했으며 사람 검토 전 확정 아님.",
            f"caption_tier={cls['tier']}",
        ],
    }


def iter_doc_chunks(jsonl_path: Path | None, document_id: str):
    if jsonl_path is None:   # 기본: 청크 저장소(text_chunks.jsonl)
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from src.data_chunking import chunk_store as CS
        yield from CS.iter_chunks(document_id=document_id)
        return
    needle = f'"document_id":"{document_id}"'
    with jsonl_path.open(encoding="utf-8") as handle:
        for line in handle:
            if needle not in line:
                continue
            rec = json.loads(line)
            if rec.get("document_id") == document_id:
                yield rec


def main() -> None:
    parser = argparse.ArgumentParser(description="사례집 캡션 패턴 추출 프로토타입")
    parser.add_argument("--jsonl", default=None, type=Path, help="이 파일만 읽음(기본: 청크 저장소)")
    parser.add_argument("--document-id", default="fc1959b68d6d1e90")
    parser.add_argument("--out", type=Path, required=True, help="추출 결과 JSONL 출력 경로")
    args = parser.parse_args()

    total = 0
    extracted = 0
    tier_counter: Counter = Counter()
    claim_counter: Counter = Counter()
    kind_counter: Counter = Counter()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as out:
        for chunk in iter_doc_chunks(args.jsonl, args.document_id):
            total += 1
            result = extract_from_chunk(chunk)
            if result is None:
                continue
            extracted += 1
            tier = next((n.split("=", 1)[1] for n in result["notes"] if n.startswith("caption_tier=")), "?")
            tier_counter[tier] += 1
            for ent in result["entities"]:
                if ent["entity_type"] == "AdvertisementClaim":
                    claim_counter[ent["mention"]] += 1
                    kind_counter[ent["attributes"]["quote_kind"]] += 1
            out.write(json.dumps(result, ensure_ascii=False) + "\n")

    summary = {
        "document_id": args.document_id,
        "total_chunks": total,
        "chunks_extracted": extracted,
        "extraction_rate": round(extracted / total, 4) if total else 0,
        "tier_breakdown": dict(tier_counter),
        "total_claims": sum(claim_counter.values()),
        "distinct_claims": len(claim_counter),
        "quote_kind_breakdown": dict(kind_counter),
        "top_claims": claim_counter.most_common(20),
        "out": str(args.out),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
