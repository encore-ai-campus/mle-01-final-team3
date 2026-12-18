"""외부 API(OpenAI 등)로 보내기 직전에 개인정보 값을 가린다 (협의 ①, 팀 확정 2026-12-18).

- 내부 시스템(백엔드·Agent DB·판정 모델 서버)에는 원문을 그대로 둔다. 외부로 나가는 사본만 가린다.
- 사람 이름: 성만 남기고 "김00"처럼 가린다. 문장 속 이름은 낱말만으로 알 수 없어, 이름이라는 단서가 있을 때만 가린다.
  - 앞 단서: "이름·성명·성함·담당자·작성자·대표자·상담사·고객명·예약자·신청자·수령인" 뒤의 이름 (예: "담당자 홍길동")
  - 뒤 단서: 이름 뒤의 호칭 "님·씨·원장·약사·박사·교수·선생님·대표님·팀장·과장·부장·실장" (예: "홍길동 원장")
  - 이름은 흔한 성으로 시작하는 2~3글자. "고객님·선생님·어머님"처럼 호칭과 붙는 일반 낱말은 뺀다.
- 주소: 가리지 않는다 (팀 결정).
- 주민등록번호·카드번호·휴대전화번호 같은 실제 값은 가린다 (수정 요청 2장 "실제 개인정보 값의 외부 전송 전 마스킹 정책 유지").
  고객센터 대표번호(1588-0000 등)는 개인정보가 아니라 그대로 둔다.
"""
from __future__ import annotations

import re

_SURNAMES = ("김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용")
_NAME = rf"[{_SURNAMES}][가-힣]{{1,2}}"
# 호칭과 붙어 흔히 쓰는 일반 낱말 (성으로 시작해도 이름이 아님)
_NOT_NAMES = {"고객", "선생", "주인", "어머", "아버", "할머", "할아", "형수", "오빠", "언니", "누나", "동생", "아드", "따님", "사모",
              "원장", "교수", "박사", "약사", "회장", "사장", "부장", "과장", "팀장", "실장", "대표", "여러", "모든", "우리", "친구",
              "가족", "남편", "아내", "고객님", "회원", "환자", "임산부", "어린이", "주부", "직원", "선배", "후배", "이웃", "장모", "장인",
              "도련", "아가", "공주", "왕자", "정말", "진짜", "이분", "그분", "저분", "한분", "모두", "여러분", "소비자"}
_LABEL = r"(?:이름|성명|성함|담당자|작성자|대표자|대표이사|상담사|고객명|예약자|신청자|수령인)"
_TITLE = r"(?:님|씨|원장님?|약사님?|박사님?|교수님?|선생님|대표님|팀장님?|과장님?|부장님?|실장님?)"
# 이름·호칭 뒤에 붙는 조사 (예: "홍길동이", "원장님의")
_JOSA = r"(?:이|가|은|는|을|를|의|께서|께|에게|도|만|과|와|이며|이고)?(?![가-힣])"
_BY_LABEL = re.compile(rf"(?P<pre>{_LABEL}\s*(?:은|는|:|：)?\s*)(?P<name>{_NAME})(?={_JOSA})")
_BY_TITLE = re.compile(rf"(?<![가-힣])(?P<name>{_NAME})(?P<post>\s?{_TITLE})(?={_JOSA})")

_VALUES: list[tuple[str, re.Pattern, str]] = [
    ("RRN", re.compile(r"(?<!\d)\d{6}\s?-\s?[1-8]\d{6}(?!\d)"), "******-*******"),
    ("CARD", re.compile(r"(?<!\d)\d{4}(?:[\s-]?\d{4}){3}(?!\d)"), "****-****-****-****"),
    ("MOBILE", re.compile(r"(?<!\d)01[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"), "010-****-****"),
]


def _hide(name: str) -> str:
    return name[0] + "0" * (len(name) - 1)


def mask_external(text: str) -> tuple[str, dict[str, int]]:
    """외부로 보낼 사본과 종류별로 가린 개수. 가릴 것이 없으면 원문 그대로."""
    counts: dict[str, int] = {}
    if not text:
        return text, counts

    def name_by_label(m: re.Match) -> str:
        if m.group("name") in _NOT_NAMES:
            return m.group(0)
        counts["NAME"] = counts.get("NAME", 0) + 1
        return m.group("pre") + _hide(m.group("name"))

    def name_by_title(m: re.Match) -> str:
        if m.group("name") in _NOT_NAMES:
            return m.group(0)
        counts["NAME"] = counts.get("NAME", 0) + 1
        return _hide(m.group("name")) + m.group("post")

    for kind, pattern, replacement in _VALUES:
        text, n = pattern.subn(replacement, text)
        if n:
            counts[kind] = n
    text = _BY_LABEL.sub(name_by_label, text)
    text = _BY_TITLE.sub(name_by_title, text)
    return text, counts
