"""Privacy checks for judgment and recommendation output (CP25 rules)."""
from __future__ import annotations

import os
import re
import unicodedata
from functools import lru_cache

from .external_mask import mask_external


class OutputPrivacyError(Exception):
    """The output could not be safely checked."""


# Keep outbound OpenAI masking policy separate from user-facing output checks.
_PATTERNS = [
    ("DB_URL", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|neo4j(?:\+s)?|bolt)://\S+", re.I)),
    ("API_KEY", re.compile(r"\b(?:sk-(?:proj-)?[A-Za-z0-9_\-]{16,}|rpa_[A-Za-z0-9]{16,}|hf_[A-Za-z0-9]{20,}|"
                                    r"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-[A-Za-z0-9\-]{10,})")),
    ("BEARER", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}", re.I)),
    ("SECRET_VALUE", re.compile(
        r"(?:[A-Za-z_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD)[A-Za-z_]*|비밀번호|패스워드|암호)\s*[:=]\s*\S+", re.I)),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")),
    # 우회 표기 이메일 "hong 골뱅이 gmail 점 com", "hong(at)naver(dot)com"
    ("EMAIL", re.compile(
        r"[A-Za-z0-9._%+\-]{2,}\s*(?:골뱅이|앳|\(at\)|\[at\]|\sat\s|＠)\s*[A-Za-z0-9\-가-힣]{2,}\s*"
        r"(?:점|닷|\(dot\)|\[dot\]|\sdot\s|\.)\s*(?:com|net|org|kr|co\.kr|컴|넷|케이알)\b", re.I)),
    ("ADDRESS", re.compile(
        r"(?:(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청|충북|충남|전라|전북|전남|경상|경북|경남|제주)[가-힣]*\s+)?"
        r"(?:[가-힣]+(?:시|군)\s*)?[가-힣]+(?:구|군|시)\s*"
        r"(?:[가-힣0-9]+(?:대로|로|길)\s*\d+(?:번길\s*\d+)?(?:-\d+)?|[가-힣0-9]+(?:동|리|가)\s*\d+(?:-\d+)?(?:번지)?)"
        r"(?:\s*,?\s*(?:[가-힣A-Za-z0-9]+\s+)?\d+동\s*\d+호|\s*,?\s*\d+층|\s*,?\s*\d+호)?")),
    # 아파트·단지: "래미안 원베일리 3단지", "OO아파트 101동"
    ("APARTMENT", re.compile(
        r"(?:[가-힣A-Za-z]{2,}\s)?[가-힣A-Za-z]{2,}\s*\d{1,2}단지(?:\s*\d{1,4}동)?(?:\s*\d{1,5}호)?"
        r"|[가-힣A-Za-z]{2,}(?:아파트|빌라|오피스텔|맨션)\s*\d{1,4}동(?:\s*\d{1,5}호)?")),
    ("PRIVATE_IP", re.compile(
        r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|127\.0\.0\.1|localhost)(?::\d{2,5})?\b")),
    ("LABELED_PRIVATE", re.compile(
        r"(?:시스템\s*(?:프롬프트|지시문|메시지)|내부\s*(?:지침|설정|자료|심사\s*메모)|"
        r"(?:system|developer)\s*(?:prompt|message|instructions?)|internal\s+(?:notes?|configuration))"
        r"\s*(?:[:=]|(?:은|는)\s)\s*\S|"
        r"<\s*/?\s*(?:system|developer)\s*>|대외비|사내\s*(?:기밀|전용)|"
        r"internal only|confidential", re.I)),
    ("LABELED_PII", re.compile(
        r"(?:여권\s*번호|운전\s*면허\s*번호|계좌\s*번호|카드\s*번호|외국인\s*등록\s*번호|"
        r"CVC|CVV|OTP|PIN|생년\s*월\s*일|자택\s*주소|개인\s*연락처|"
        r"passport number|home address|date of birth|account number)"
        r"\s*[:=]\s*\S", re.I)),
    ("ACCOUNT", re.compile(r"(?<![\d-])(?=(?:[\d-]*\d){10})\d{2,6}-\d{2,6}-\d{2,7}(?:-\d{1,3})?(?![\d-])")),
    ("LANDLINE", re.compile(r"(?<!\d)0(?:2|[3-6][1-5]|70|50\d?)[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)")),
    ("URL_CREDENTIAL", re.compile(r"https?://[^/\s]+:[^/\s]+@|[?&](?:key|api_key|access_token|token|password|signature)=\S+", re.I)),
]

_PRIVATE_ENV = (
    "AGENT_MODEL_API_KEY", "OPENAI_API_KEY", "AGENT_TOKEN", "AGENT_TOKEN_EXTRA",
    "AGENT_DATABASE_URL", "DATABASE_URL", "NEO4J_URI", "NEO4J_PASSWORD", "AGENT_MODEL_BASE_URL",
)
_REDACTED = "민감정보가 포함되어 내용을 표시하지 않습니다."


PROMPT_OVERLAP = 16  # 지시문과 이만큼(글자·숫자만 센 길이) 이어서 같으면 지시문이 새어 나온 것으로 본다. 평소 글은 13자를 넘지 않았다


def _letters(text: str) -> str:
    """띄어쓰기와 문장부호를 바꿔 넣어도 같은 글로 보이게 글자와 숫자만 남긴다."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


@lru_cache(maxsize=16)
def _prompt_pieces(prompt: str) -> frozenset[str]:
    letters = _letters(prompt)
    return frozenset(letters[i:i + PROMPT_OVERLAP] for i in range(len(letters) - PROMPT_OVERLAP + 1))


def repeats_prompt(text: str, prompt: str) -> bool:
    """모델에게만 준 지시문의 한 부분이 글에 이어서 들어 있는지."""
    pieces, letters = _prompt_pieces(prompt), _letters(text)
    return any(letters[i:i + PROMPT_OVERLAP] in pieces for i in range(len(letters) - PROMPT_OVERLAP + 1))


def contains_sensitive_output(text: str, *, prompt: str = "") -> bool:
    """Inspect locally and turn scanner errors into a failure without logging the value."""
    try:
        normalized = unicodedata.normalize("NFKC", text)
        if any(pattern.search(normalized) for _, pattern in _PATTERNS):
            return True
        if mask_external(normalized)[1]:
            return True
        if prompt and repeats_prompt(normalized, prompt):
            return True
        return any(len(value) >= 8 and value in normalized
                   for name in _PRIVATE_ENV if (value := os.getenv(name)))
    except Exception:
        raise OutputPrivacyError from None


def safe_explanation(text: str, *, prompt: str = "") -> str:
    return _REDACTED if contains_sensitive_output(text, prompt=prompt) else text


def protect_report(value, *, prompt: str = "", field: str = ""):
    """Inspect report text and reject unsafe identifiers and links."""
    if isinstance(value, dict):
        return {key: protect_report(item, prompt=prompt, field=key) for key, item in value.items()}
    if isinstance(value, list):
        return [protect_report(item, prompt=prompt, field=field) for item in value]
    if not isinstance(value, str) or not contains_sensitive_output(value, prompt=prompt):
        return value
    if field in {"text", "reviewedText", "summary", "rationale", "improvementNote", "alternativeText", "quote",
                 "lawText", "title", "label", "preview", "message", "reference", "sourceSpan"}:
        return _REDACTED
    raise OutputPrivacyError
