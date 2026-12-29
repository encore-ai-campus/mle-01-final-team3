"""조각만 읽어서는 금지 조항인지 예외 조항인지 알 수 없는 법령 근거에 설명 한 줄을 붙이는 옵션 (기본 켜짐, 2026-12-29 운영 결정).

Evidence.conditions에 설명을 더한다. 끄려면 SEARCH_EVIDENCE_NOTES=off. 판정 모델은 근거마다 조문 위치·본문·conditions를
받지만 문서 이름과 상위 문장은 받지 않는다. 그래서 아래 조각은 뜻이 반대로 읽힐 수 있다.
  - 시행령 별표 1 제3호 가~라목: 본문은 "…나타내는 표시ㆍ광고"로 끝나고, "제외한다"는 말은 상위 행(R012)에만 있다.
  - 「식품등의 부당한 표시 또는 광고의 내용 기준」 제2조 각 목: 부당한 표시ㆍ광고라는 말이 제2조 머리글에만 있다.
설명은 상위 문장에 적힌 내용만 옮긴다. 근거를 더하거나 빼지 않고 순서도 바꾸지 않는다.
개정판이 새 문서 ID로 들어오면 원문을 확인하고 아래 ID를 고친다.
"""
import os
import re

DECREE = "426e03491e10c123"  # 식품 등의 표시ㆍ광고에 관한 법률 시행령
UNFAIR_NOTICE = "bc579008458506dd"  # 식품등의 부당한 표시 또는 광고의 내용 기준
FUNCTIONAL_NOTICE = "7d220f707bc9e05e"  # 부당한 표시 또는 광고로 보지 아니하는 식품등의 기능성 표시 또는 광고에 관한 규정

FUNCTIONAL_EXCEPTION = "별표 1 제3호의 예외: 이 내용에 해당하는 표시ㆍ광고는 제3호의 부당한 표시ㆍ광고에서 제외한다"
UNFAIR_ITEM = ("「식품등의 부당한 표시 또는 광고의 내용 기준」 제2조: 부당한 표시ㆍ광고의 내용을 정한 항목"
               "(본문에 '제외한다'는 단서가 있으면 그 경우는 제외)")
UNUSED_EXCEPTION = ("「식품등의 부당한 표시 또는 광고의 내용 기준」 제2조 제5호의 예외: "
                    "이 내용에 해당하는 표시ㆍ광고는 제5호의 부당한 표시ㆍ광고에서 제외한다")
FUNCTIONAL_SCOPE = ("「부당한 표시 또는 광고로 보지 아니하는 식품등의 기능성 표시 또는 광고에 관한 규정」: "
                    "부당한 표시ㆍ광고로 보지 않는 범위와 요건을 정한 규정")

_ANNEX1_FUNCTIONAL_EXCEPTIONS = frozenset(f"{DECREE}:B001:R{row:03d}" for row in (13, 14, 15, 16))
_UNFAIR_ITEM = re.compile(rf"^{UNFAIR_NOTICE}:A002:I00[12346](?::M\d+)?$")
_UNUSED_EXCEPTION = re.compile(rf"^{UNFAIR_NOTICE}:A002:I005:M\d+$")


def evidence_notes_enabled(env=None) -> bool:
    """SEARCH_EVIDENCE_NOTES. 설정하지 않으면 켠다(2026-12-29 운영 결정). off면 끈다."""
    env = os.environ if env is None else env
    return (env.get("SEARCH_EVIDENCE_NOTES") or "on").strip().lower() not in {"off", "0", "false", "no"}


def evidence_notes(chunk_id: str | None) -> list[str]:
    """Evidence.conditions에 더할 설명. 해당하지 않는 청크는 빈 목록."""
    chunk_id = chunk_id or ""
    if chunk_id in _ANNEX1_FUNCTIONAL_EXCEPTIONS:
        return [FUNCTIONAL_EXCEPTION]
    if _UNFAIR_ITEM.match(chunk_id):
        return [UNFAIR_ITEM]
    if _UNUSED_EXCEPTION.match(chunk_id):
        return [UNUSED_EXCEPTION]
    if chunk_id.startswith(f"{FUNCTIONAL_NOTICE}:"):
        return [FUNCTIONAL_SCOPE]
    return []