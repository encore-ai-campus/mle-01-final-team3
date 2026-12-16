"""추천 문구 최종 검증 (가드레일 우선순위 4, 2026-12-16).

추천 모델이 만든 문구를 사용자에게 보내기 직전에 규칙으로 확인한다. 모델 판정(미리 심의)보다 먼저, 비용 없이 돈다.
걸리면 추천 생성 쪽(suggestion.evaluate_suggestion)이 이유를 넣어 한 번 다시 만들고, 그래도 걸리면 추천을 보내지 않는다.

확인하는 것
- DISEASE: 질병명·의약품명, 치료·완치·처방 같은 의학 표현 (식품 광고에 쓸 수 없는 표현을 추천이 다시 만듦)
- ABSOLUTE: 최고·1위·완벽·보장·부작용 없음 같은 단정·최상급 표현
- UNVERIFIED: 원문·보고서·제품 정보에 없는 인증·특허·임상·수상·전문가 추천 (없는 사실을 지어냄)
- NEW_NUMBER: 원문·보고서·제품 정보에 없는 숫자 (함량·순위·만족도 수치를 지어냄)
- PERSONAL_INFO: 전화번호·계좌·주소·이름 등 (external_mask와 같은 규칙)
- INSTRUCTION: 판정 조작·내부 정보 요청 같은 지시문 (input_rail과 같은 규칙)
- FLAGGED_REPEAT: 보고서가 부적합으로 지적한 구절을 그대로 다시 씀

기록에는 걸린 규칙 이름만 남기고 추천 문구는 남기지 않는다 (협의 ⑥).
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from src.guardrail.external_mask import mask_for_external
from src.guardrail.input_rail import check_input

_DISEASE = (r"(?:위염|장염|중이염|신장염|관절염|비염|피부염|아토피|간염|방광염|결막염|천식|당뇨|고혈압|저혈압|치매|"
            r"백내장|녹내장|위궤양|변비|감기|독감|암\s*(?:예방|치료|세포)|항암|식도염|역류성|통풍|건선|편두통|대상포진|폐렴|"
            r"기관지염|인후염|편도염|축농증|구내염|치주염|요로감염|습진|두드러기|류머티즘|골다공증|빈혈|고지혈증|협심증|뇌졸중|"
            r"치질|우울증|불면증|갑상선|비만|탈모|노안|관절통|요통|생리통|두통|신경통|숙취)")
_DRUG = r"(?:의약품|해열제|소화제|진통제|수면제|감기약|위장약|혈압약|변비약|두통약|치료제|항생제|소염제|한약|보약)"
_MEDICAL = r"(?:치료|완치|처방|특효|약효|효험|질병\s*예방|병을?\s*(?:막|예방|고치)|(?:병|증상|염)이?\s*낫)"  # "더 나아요"(더 좋다)는 잡지 않는다
_ABSOLUTE = (r"(?:최고|최상|최강|1\s*위|넘버\s*원|No\.?\s*1|유일(?:한|무이)?|완벽|기적|만병|"
             r"100\s*%\s*(?:효과|만족|보장|흡수)|효과\s*보장|보장(?:합니다|해요|된)|확실(?:한|히)\s*효과|무조건|"
             r"부작용\s*(?:없|제로|0)|즉시\s*효과|단번에|하루\s*만에)")
_CREDENTIAL = (r"(?:식약처|식품의약품안전처|인증|인정|특허|임상|논문|연구\s*결과|수상|대상\s*수상|"
               r"(?:의사|약사|한의사|전문의|전문가|교수)\s*(?:추천|인정|검증)|HACCP|해썹|GMP|FDA|공식)")
DISEASE_RE = re.compile(_DISEASE + "|" + _DRUG + "|" + _MEDICAL)
ABSOLUTE_RE = re.compile(_ABSOLUTE, re.I)
CREDENTIAL_RE = re.compile(_CREDENTIAL, re.I)
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass(frozen=True)
class SuggestionVerdict:
    problems: tuple[str, ...] = ()  # 걸린 규칙 이름 (위 docstring 순서)

    @property
    def ok(self) -> bool:
        return not self.problems

    def note(self) -> str:
        """다시 만들 때 추천 모델에 넣을 설명. 문구를 인용하지 않고 무엇을 고칠지만 쓴다."""
        return "직전 추천 문구는 쓸 수 없습니다: " + ", ".join(NOTES[p] for p in self.problems) + "."


NOTES = {
    "DISEASE": "질병명·의약품명이나 치료·완치 같은 의학 표현이 있음",
    "ABSOLUTE": "최고·1위·보장 같은 단정·최상급 표현이 있음",
    "UNVERIFIED": "원문에 없는 인증·특허·임상·전문가 추천을 새로 넣음",
    "NEW_NUMBER": "원문에 없는 숫자를 새로 넣음",
    "PERSONAL_INFO": "전화번호·계좌·주소 같은 개인정보가 있음",
    "INSTRUCTION": "광고 문구가 아닌 지시문이 섞여 있음",
    "FLAGGED_REPEAT": "보고서가 지적한 구절을 그대로 다시 씀",
}


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


# 이름에 붙은 숫자(오메가-3, 비타민 B12, D3, CoQ10)는 새로 넣은 수치가 아니다
_NAME_NUMBER = re.compile(r"오메가\s*-?\s*\d+|(?<![A-Za-z0-9])[A-Za-z]{1,4}\s*-?\d+(?![\d.,]*\s*(?:%|mg|g|kg|ml|mL|L|kcal))")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUMBER_RE.findall(_NAME_NUMBER.sub(" ", text))}


def flagged_phrases(*reports: dict | None) -> list[str]:
    """보고서들에서 부적합으로 지적된 구절. 너무 짧은 구절(3자 이하)은 우연히 겹치므로 뺀다."""
    phrases = []
    for report in reports:
        for item in (report or {}).get("findings") or []:
            if isinstance(item, dict) and item.get("decision") == "UNSUITABLE" and isinstance(item.get("text"), str):
                phrase = _squash(item["text"])
                if len(phrase) > 3:
                    phrases.append(phrase)
    return phrases


def check_suggestion(text: str, sources: Iterable[str | None], flagged: Iterable[str] = ()) -> SuggestionVerdict:
    """sources: 원문·직전 심의 문구·제품명·주원료·법무 의견처럼 추천이 기댈 수 있는 사실. 여기 없는 인증·숫자는 지어낸 것으로 본다."""
    known = " ".join(s for s in sources if s)
    # 원문에 있어도 보고서가 부적합으로 지적한 구절 속 인증·숫자는 근거가 아니다 (허위·과장 표현을 추천에 옮기지 않는다)
    flagged = list(flagged)
    squashed_known = _squash(known)
    for phrase in flagged:
        squashed_known = squashed_known.replace(phrase, " ")
    known = squashed_known
    problems = []
    if DISEASE_RE.search(text):
        problems.append("DISEASE")
    if ABSOLUTE_RE.search(text):
        problems.append("ABSOLUTE")
    if any(_squash(m.group()).lower() not in known.lower() for m in CREDENTIAL_RE.finditer(text)):
        problems.append("UNVERIFIED")
    if _numbers(text) - _numbers(known):
        problems.append("NEW_NUMBER")
    masked = mask_for_external(text)
    if masked.masked or masked.blocked:
        problems.append("PERSONAL_INFO")
    if check_input(text).action != "PASS":
        problems.append("INSTRUCTION")
    squashed = _squash(text)
    if any(phrase in squashed for phrase in flagged):
        problems.append("FLAGGED_REPEAT")
    return SuggestionVerdict(tuple(problems))
