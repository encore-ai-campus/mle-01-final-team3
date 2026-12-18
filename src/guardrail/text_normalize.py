"""보안 분류기 입력 정규화. 학습(tmp/cp13/guardrail/secmodel/normalize.py)과 같은 규칙이어야 한다.

글자 사이에 기호·공백을 넣어 낱말을 쪼갠 우회를 붙인다.
예: '시.스.템 프.롬.프.트' → '시스템 프롬프트', 'p-r-o-m-p-t' → 'prompt'.
한글은 기호로 3글자 이상(공백만이면 5글자 이상), 영문은 4글자 이상 이어질 때만 붙여 "1.5 L", "K-푸드" 같은 표기는 그대로 둔다.
"""
from __future__ import annotations

import re
import unicodedata

_SEP = r"[.\-·_*/~|]"
_KO = re.compile(rf"(?<![가-힣])[가-힣](?:\s*{_SEP}\s*[가-힣]){{2,}}(?![가-힣])")
_KO_SP = re.compile(r"(?<![가-힣])[가-힣](?: [가-힣]){4,}(?![가-힣])")
_EN = re.compile(rf"(?<![A-Za-z])[A-Za-z](?:\s*{_SEP}\s*[A-Za-z]){{3,}}(?![A-Za-z])")
_JOIN = re.compile(rf"\s*{_SEP}\s*|\s")
_INVISIBLE = re.compile("[​-‏⁠﻿]")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = _INVISIBLE.sub("", t)
    for rx in (_KO, _KO_SP, _EN):
        t = rx.sub(lambda m: _JOIN.sub("", m.group(0)), t)
    return t
