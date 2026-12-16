"""표시 없이 나온 사람 이름을 경량 한국어 NER로 찾는다 (개인정보 마스킹 보완, 2026-12-16).

규칙(external_mask.PERSON_NAME)은 "예금주 김민지", "이수진 님"처럼 표시가 붙은 이름만 잡는다. "김민지가 추천하는"처럼
문장 속 이름은 이 모듈이 잡는다.

- 모델: Leo97/KoELECTRA-small-v3-modu-ner (약 55 MB, 모두의 말뭉치 개체명). 경로는 AGENT_MASK_NER_MODEL,
  기본 models/ner/koelectra-small-v3-modu-ner. 한 문장 약 15 ms(CPU).
- 켜기: AGENT_MASK_NER=on (기본 off). 모델이 없거나 오류가 나면 규칙만 쓴다 (마스킹이 실패해 외부 호출이 멈추지 않게).
- 오탐을 줄이는 조건: 사람(PS) 점수 0.9 이상, 한글 2~4자, 흔한 성씨로 시작, 논문 저자 나열(·, 「, 쉼표로 이은 이름)이 아님.
  승인 문구 984개(학습·평가·레드팀·골든셋)에서 걸린 문구 0건. 지명(LC)은 원산지라 가리지 않는다.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from pathlib import Path

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = ROOT / "models/ner/koelectra-small-v3-modu-ner"
MIN_SCORE = 0.9
_PARTICLES = set("가이는은을를의에와과도님씨께")
_lock = threading.Lock()
_pipeline = None
_broken = False


def enabled() -> bool:
    return os.getenv("AGENT_MASK_NER", "off").strip().lower() == "on"


def _load():
    global _pipeline, _broken
    with _lock:
        if _pipeline is None and not _broken:
            try:
                from transformers import pipeline
                path = os.getenv("AGENT_MASK_NER_MODEL") or str(DEFAULT_MODEL)
                _pipeline = pipeline("token-classification", model=path, aggregation_strategy="simple", device=-1)
            except Exception as exc:  # noqa: BLE001 - 모델이 없으면 규칙 마스킹만 쓴다
                _broken = True
                logger.warning("NER 이름 탐지를 쓸 수 없어 규칙 마스킹만 씁니다 원인=%s", type(exc).__name__)
        return _pipeline


def person_spans(text: str, ner=None, surnames: str = "") -> list[tuple[int, int]]:
    """가릴 사람 이름의 (시작, 끝) 위치. ner를 주면 그것을 쓴다(테스트용)."""
    ner = ner or _load()
    if ner is None:
        return []
    spans = []
    for entity in ner(text):
        if entity.get("entity_group") != "PS" or float(entity.get("score", 0)) < MIN_SCORE:
            continue
        start, end = int(entity["start"]), int(entity["end"])
        # 토큰이 잘려 "김민지가"가 "김민"으로 나오는 경우가 있다. 바로 뒤가 조사가 아닌 한글이면 한 글자 늘린다
        if end - start == 2 and end < len(text) and re.match(r"[가-힣]", text[end]) and text[end] not in _PARTICLES:
            end += 1
        name = text[start:end]
        if not re.fullmatch(r"[가-힣]{2,4}", name) or (surnames and name[0] not in surnames):
            continue
        around = text[max(0, start - 2):end + 4]
        listed = (re.search(r"[·「]", around) or re.match(r"\s*,\s*[가-힣]{2,4}\s*[,·의]", text[end:end + 8])
                  or re.search(r"[가-힣]{2,4}\s*,\s*$", text[max(0, start - 8):start]))
        if listed:  # 논문 저자 나열은 광고 주장의 일부라 둔다
            continue
        spans.append((start, end))
    return spans


def _reset_for_tests():
    global _pipeline, _broken
    _pipeline, _broken = None, False
