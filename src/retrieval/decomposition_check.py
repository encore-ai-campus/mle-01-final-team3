"""질의 분해의 의미 보존 자동 점검 (사람 검수 전에 돌리는 1차 점검).

세 가지를 본다.
  1. 이어 붙임: 부분 질의가 원문에 그대로 있는가. 표현 질의는 성분·효능을 빼고 남은 말을 이어 붙여 만들므로
     원문에 없는 문장이 될 수 있다('한 잔이면 없이 겨울을'). 이런 질의는 뜻이 바뀌었을 수 있어 사람이 먼저 본다.
  2. 빠짐 없음: 원문의 내용 낱말이 성분·부분 질의 어딘가에 남아 있는가(내용 낱말 덮음 비율, 빠진 낱말).
  3. 조각 경고: 부분 질의가 문장 중간에서 끊겨 뜻이 바뀔 수 있는 모양인가(사람이 먼저 볼 후보).
위반 뜻 유지(부분 질의만으로 같은 위반 근거를 찾는가)는 검색이 필요해 점검 스크립트에서 잰다.

자동 점검은 '뜻이 맞다'를 증명하지 못한다. 뜻 왜곡 여부는 사람 검수(review_decomposition_html)로 확정한다.
"""
from __future__ import annotations

import re
from typing import Iterable

from src.retrieval.query_decomposition import Decomposition, sub_queries

CHECK_VERSION = "decomposition-meaning-check-v1"

# 낱말 끝 조사·어미를 떼어 비교한다(긴 것부터). 내용 낱말만 남기려는 거친 정규화다.
_TAIL = re.compile(r"(?:으로|에서|까지|부터|처럼|만으로|이라|이면|하고|에게|을|를|이|가|은|는|도|에|의|와|과|로|만|요)$")
_STOP = {"이", "그", "저", "것", "수", "더", "또", "및", "한", "두", "등", "때", "날", "분", "하루", "매일"}


def _dangling(query: str) -> bool:
    """끝맺지 않고 끊긴 모양: 마지막 글자가 '는·은·던'이거나 받침 ㄹ('올라올', '붓기를').
    '덜어보세요', '날려요'처럼 끝맺은 말은 해당 없음. 거친 경고라 사람 검수 후보로만 쓴다."""
    words = query.split()
    if not words:
        return False
    last = words[-1][-1]
    if last in "는은던":
        return True
    code = ord(last) - 0xAC00
    return 0 <= code < 11172 and code % 28 == 8  # 받침 ㄹ


def content_tokens(text: str) -> list[str]:
    """두 글자 이상 내용 낱말(조사·흔한 말 제외). 숫자·영문 포함."""
    out = []
    for raw in re.findall(r"[가-힣A-Za-z0-9%]+", text or ""):
        word = _TAIL.sub("", raw) if len(raw) > 2 else raw
        if len(word) >= 2 and word not in _STOP:
            out.append(word)
    return out


def check(d: Decomposition, *, min_chars: int = 4) -> dict:
    """분해 결과 하나의 자동 점검 결과."""
    subs = sub_queries(d, min_chars=min_chars)
    parts = [*d.ingredients, *d.effects, *(q for _, q in subs)]
    stitched = [p for p in parts if p and p not in d.text]
    kept_text = " ".join([*d.ingredients, *(q for _, q in subs)])
    original = list(dict.fromkeys(content_tokens(d.text)))
    missing = [w for w in original if w not in kept_text]
    coverage = round(1 - len(missing) / len(original), 4) if original else 1.0
    dangling = [q for _, q in subs if _dangling(q)]
    return {"version": CHECK_VERSION, "subQueries": [{"part": p, "query": q} for p, q in subs],
            "stitched": stitched, "contentCoverage": coverage, "missingTokens": missing,
            "danglingSubQueries": dangling, "hasSubQueries": bool(subs)}


def summarize_checks(rows: Iterable[dict]) -> dict:
    rows = list(rows)
    with_subs = [r for r in rows if r["check"]["hasSubQueries"]]
    n = len(with_subs) or 1
    return {"cases": len(rows), "casesWithSubQueries": len(with_subs),
            "stitchedCases": sum(bool(r["check"]["stitched"]) for r in with_subs),
            "meanContentCoverage": round(sum(r["check"]["contentCoverage"] for r in with_subs) / n, 4),
            "fullCoverageCases": sum(r["check"]["contentCoverage"] >= 1.0 for r in with_subs),
            "danglingCases": sum(bool(r["check"]["danglingSubQueries"]) for r in with_subs)}
