"""청크를 내용 모양에 따라 추출 경로로 분기한다.

경로:
- "structured"   : 구조화 레코드(JSON 필드) → structured_mapper
- "legal"        : 법령 조문 청크(article/paragraph/item) → legal_parser
- "ocr_caption"  : OCR 사례집 캡션('표현' 등으로 광고) → pattern_extractor + llm_verify
- "llm_nerre"    : 깨끗한 서술 자유텍스트 → llm_ner_re
- "skip"         : 추출 대상 아님(빈/장식/노이즈만)
"""
from __future__ import annotations

from . import common as C
from . import structured_mapper as SM
from . import pattern_extractor as PE

MIN_TEXT_LEN = 10


def route(chunk: dict) -> str:
    text = (chunk.get("text") or "").strip()

    # 1) 구조화 레코드 (JSON 필드가 매핑 가능한가)
    fields = C.record_fields(chunk)
    if fields and SM.detect_kind(chunk, fields) is not None:
        return "structured"

    # 2) 법령 조문 (조 번호가 있는 조문 청크)
    if chunk.get("chunk_type") in ("article", "item", "paragraph", "subitem") and chunk.get("article") is not None:
        return "legal"

    # 3) OCR 사례집 캡션 (규칙 패턴이 표현을 뽑으면)
    if chunk.get("chunk_type") == "case" and not fields:
        if PE.extract_expressions(text):
            return "ocr_caption"

    # 4) 너무 짧거나 비면 skip
    if len(text) < MIN_TEXT_LEN:
        return "skip"

    # 5) 나머지 서술 자유텍스트 → LLM NER/RE
    return "llm_nerre"
