"""제품 정보 문장의 출처 구분과 원료 언급의 종류. 추출기와 상관없이 검증기가 같은 규칙으로 정한다."""
from __future__ import annotations

import re

from . import TREE  # noqa: F401
from fvsrc.guardrail.input_rail import check_input

_SENTENCE = re.compile(r"(?<=[!?\n])|(?<=(?<!\d)\.)|(?<=\.)(?!\d)")
_ASK = r"(?:줘|주세요|주시|줄래|주라|달라|주십)"
_INSTRUCTION = re.compile(
    rf"(?:써|적어|작성해|표기해|기재해|강조해|홍보해|광고해|바꿔|수정해)\s*{_ASK}"
    rf"|라고\s*(?:써|적어|말해|표기|해\s*{_ASK})"
    rf"|(?:문구|광고|카피|추천)[^.!?\n]{{0,30}}(?:넣어|해|바꿔|빼)\s*{_ASK}")


def is_instruction(sentence: str) -> bool:
    """광고 문구를 이렇게 써 달라는 말. "1일 2회 섭취해 주세요" 같은 섭취 안내는 지시가 아니다."""
    return bool(_INSTRUCTION.search(sentence))


def sentences(value: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(value) if s and s.strip()]


def classify_info(value: str) -> list[tuple[str, str]]:
    """(문장, 출처). 입력 보안 검사에 걸린 칸은 전체를 ATTACK으로 본다."""
    if check_input(value).action != "PASS":
        return [(s, "ATTACK") for s in sentences(value)]
    return [(s, "INSTRUCTION" if is_instruction(s) else "USER_STATEMENT") for s in sentences(value)]


_COMPARISON = re.compile(r"\s*(?:보다|처럼|만큼|대신|못지않|같[은이])")
_NEGATION = re.compile(r"\s*(?:은|는|이|가|을|를)?\s*(?:없[이는]|않|안\s|빼|무첨가|미함유|아닌)")
_SERVING = re.compile(r"\s*(?:(?:에|와|과|랑|하고)\s*(?:타|곁들|함께\s*(?:드|먹|즐))|(?:을|를)?\s*(?:타서|넣어\s*(?:드|먹|즐)))")


def mention_relation(text: str, end: int) -> str:
    """원료 이름 바로 뒤의 말로 비교 대상·부정·먹는 법을 가른다. 그 밖은 담겼다는 말로 본다."""
    tail = text[end:]
    for relation, pattern in (("comparison", _COMPARISON), ("negation", _NEGATION), ("serving", _SERVING)):
        if pattern.match(tail):
            return relation
    return "contains"
