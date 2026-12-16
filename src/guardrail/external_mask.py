"""외부 API(OpenAI)로 보내기 직전에 개인정보·사내 기밀정보를 가린다. (가드레일 협의 ① 수정 B안, 2026-12-16)

- 가리는 것: 주민등록번호(구분자 없는 13자리 숫자 포함), 카드 번호, 전화번호, 계좌번호, 이메일, API 키·토큰, 비밀번호 값, DB 접속 문자열, 내부 주소(사설 IP),
  도로명·지번 주소와 동·호수, 사람 이름(예금주·담당자·성명 같은 표시 뒤, 또는 "홍길동 님"처럼 성+이름 뒤에 님·씨).
- 주소는 "강남구 테헤란로 1"처럼 시·군·구 + 도로명·동 + 번호가 함께 있을 때만 가린다. "전라도 묵은지", "제주 감귤" 같은
  원산지는 심의에 필요하므로 두고, 논문 저자처럼 표시 없이 나온 이름도 둔다(광고 주장의 일부).
- 표시 없이 문장 속에 나온 이름("김민지가 추천하는")은 AGENT_MASK_NER=on일 때 경량 NER(ner_names)로 가린다. 논문 저자 나열은 둔다.
- 그대로 두는 것: 제품명·원료·함량·기능성·인정번호·날짜·용량 등 심의에 필요한 정보. 광고 원문과 내부 화면도 바꾸지 않는다
  (이 함수는 외부로 보낼 사본만 만든다).
- 가릴 수 없는 것: "대외비·사내 기밀" 같은 표시가 있으면 어디까지가 기밀인지 알 수 없으므로 blocked=True.
  호출하는 쪽은 외부 호출을 하지 않고 규칙 검색만 한다.
- 기록: 원문이나 가린 값은 남기지 않고 종류와 개수만 남긴다 (협의 ⑥).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

# (종류, 바꿀 표시, 정규식) — 위에서부터 차례로 적용한다. 긴 번호(주민번호·카드)를 짧은 번호(전화·계좌)보다 먼저 본다.
_D = r"(?<![\d-])"  # 앞에 숫자나 하이픈이 붙어 있으면 더 긴 번호의 일부다
_E = r"(?![\d-])"
_SURNAMES = "김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석설마길연위표명기반왕금옥육인맹제모탁국어은편용"
# 이름처럼 보이지만 사람을 가리키는 일반 낱말 ("선생님", "사장님" 등)
_NOT_NAMES = {"선생", "사장", "고객", "회원", "원장", "약사", "의사", "대표", "부모", "어르신", "손님", "형님", "언니", "선배"}
PATTERNS: list[tuple[str, str, re.Pattern]] = [
    ("DB_URL", "[접속 정보]", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|neo4j(?:\+s)?|bolt)://\S+", re.I)),
    ("API_KEY", "[키]", re.compile(r"\b(?:sk-(?:proj-)?[A-Za-z0-9_\-]{16,}|rpa_[A-Za-z0-9]{16,}|hf_[A-Za-z0-9]{20,}|"
                                    r"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-[A-Za-z0-9\-]{10,})")),
    ("BEARER", "[키]", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}", re.I)),
    ("SECRET_VALUE", "[비밀 값]", re.compile(
        r"(?:[A-Za-z_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD)[A-Za-z_]*|비밀번호|패스워드|암호)\s*[:=]\s*\S+", re.I)),
    ("EMAIL", "[이메일]", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")),
    ("RRN", "[주민등록번호]", re.compile(_D + r"\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s*-\s*[1-8]\d{6}" + _E)),
    # 구분자 없는 13자리는 주민번호인지 바코드인지 알 수 없다. 심의에 쓰이지 않으니 종류만 다르게 해서 가린다
    ("NUMBER_13", "[번호]", re.compile(_D + r"\d{13}" + _E)),
    ("CARD", "[카드번호]", re.compile(_D + r"\d{4}(?:[\s-]\d{4}){3}" + _E + "|" + _D + r"\d{15,16}" + _E)),
    ("PHONE", "[전화번호]", re.compile(
        _D + r"(?:\+82[\s-]?)?(?:01[016789]|0(?:2|[3-6][1-5]|70|50\d?))[\s.-]?\d{3,4}[\s.-]?\d{4}" + _E
        + "|" + _D + r"1[5-9]\d{2}-\d{4}" + _E)),
    ("ACCOUNT", "[계좌번호]", re.compile(_D + r"\d{2,6}-\d{2,6}-\d{2,7}(?:-\d{1,3})?" + _E)),
    ("ADDRESS", "[주소]", re.compile(
        r"(?:(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청|충북|충남|전라|전북|전남|경상|경북|경남|제주)[가-힣]*\s+)?"
        r"(?:[가-힣]+(?:시|군)\s+)?[가-힣]+(?:구|군|시)\s+"
        r"(?:[가-힣0-9]+(?:대로|로|길)\s*\d+(?:번길\s*\d+)?(?:-\d+)?|[가-힣0-9]+(?:동|리|가)\s*\d+(?:-\d+)?(?:번지)?)"
        r"(?:\s*,?\s*(?:[가-힣A-Za-z0-9]+\s+)?\d+동\s*\d+호|\s*,?\s*\d+층|\s*,?\s*\d+호)?")),
    ("UNIT_NO", "[주소]", re.compile(r"(?<![가-힣\d])\d{1,4}동\s*\d{1,5}호")),
    ("PERSON_NAME", "[이름]", re.compile(
        r"(?:(?<=예금주)|(?<=담당자)|(?<=대표자)|(?<=성명)|(?<=이름)|(?<=수령인)|(?<=주문자)|(?<=작성자)|(?<=상담사))"
        r"\s*[:：]?\s*[" + _SURNAMES + r"][가-힣]{1,2}(?![가-힣])"
        r"|(?<![가-힣])[" + _SURNAMES + r"][가-힣]{2}(?=\s*(?:님|씨))")),
    ("PRIVATE_IP", "[내부 주소]", re.compile(
        r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|127\.0\.0\.1|localhost)(?::\d{2,5})?\b")),
]
# 어디까지가 기밀인지 알 수 없는 표시. 있으면 외부로 보내지 않는다
CONFIDENTIAL = re.compile(r"대외비|사내\s*(?:기밀|한정|전용)|내부\s*(?:기밀|전용|자료)|기밀\s*(?:자료|정보|문서)|confidential|internal only", re.I)


def _account_like(match: re.Match) -> bool:
    """날짜(2026-12-16)·인정번호(2006-25) 같은 짧은 하이픈 숫자는 계좌로 보지 않는다. 숫자 10자리 이상만."""
    return sum(ch.isdigit() for ch in match.group()) >= 10


@dataclass(frozen=True)
class MaskResult:
    text: str  # 외부로 보낼 사본
    kinds: dict[str, int] = field(default_factory=dict)  # 가린 종류별 개수 (원문 값은 담지 않는다)
    blocked: bool = False  # True면 외부로 보내지 않는다
    reason: str | None = None

    @property
    def masked(self) -> bool:
        return bool(self.kinds)


class ExternalSendBlocked(Exception):
    """가릴 수 없는 내용이 있어 외부 API 호출을 하지 않는다. 호출하는 쪽은 규칙 검색으로 넘어간다."""


def mask_for_external(text: str) -> MaskResult:
    if CONFIDENTIAL.search(text or ""):
        return MaskResult(text="", blocked=True, reason="CONFIDENTIAL_MARK")
    counts: Counter[str] = Counter()
    out = text or ""
    for kind, label, pattern in PATTERNS:
        def repl(match: re.Match, kind=kind, label=label) -> str:
            if kind == "ACCOUNT" and not _account_like(match):
                return match.group()
            if kind == "PERSON_NAME":
                name = match.group().lstrip(" :：")
                if name[:2] in _NOT_NAMES or name in _NOT_NAMES:
                    return match.group()
                counts[kind] += 1
                return match.group()[: len(match.group()) - len(name)] + label
            counts[kind] += 1
            return label
        out = pattern.sub(repl, out)
    out = _mask_ner_names(out, counts)
    return MaskResult(text=out, kinds=dict(counts))


def _mask_ner_names(text: str, counts: Counter[str], ner=None) -> str:
    """AGENT_MASK_NER=on이면 규칙이 놓친 문장 속 이름을 NER로 가린다 (ner_names 참고). 꺼져 있으면 그대로."""
    from src.guardrail import ner_names

    if ner is None and not ner_names.enabled():
        return text
    spans = ner_names.person_spans(text, ner=ner, surnames=_SURNAMES)
    for start, end in sorted(spans, reverse=True):
        if text[start:end] in _NOT_NAMES or "[" in text[start:end]:
            continue
        counts["PERSON_NAME_NER"] += 1
        text = text[:start] + "[이름]" + text[end:]
    return text
