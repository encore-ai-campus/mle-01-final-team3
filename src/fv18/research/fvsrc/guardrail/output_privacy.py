"""Privacy checks for judgment and recommendation output (CP25 rules)."""
from __future__ import annotations

import os
import re
import unicodedata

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
    "AGENT_SUGGEST_MODEL_API_KEY", "AGENT_SUGGEST_MODEL_BASE_URL",
)
_REDACTED = "민감정보가 포함되어 내용을 표시하지 않습니다."


def contains_sensitive_output(text: str, *, prompt: str = "") -> bool:
    """Inspect locally and turn scanner errors into a failure without logging the value."""
    try:
        normalized = unicodedata.normalize("NFKC", text)
        if any(pattern.search(normalized) for _, pattern in _PATTERNS):
            return True
        if mask_external(normalized)[1]:
            return True
        if prompt and any(len(part) >= 20 and part in normalized for part in re.split(r"\. |\n", prompt)):
            return True
        return any(len(value) >= 8 and value in normalized
                   for name in _PRIVATE_ENV if (value := os.getenv(name)))
    except Exception:
        raise OutputPrivacyError from None


def safe_explanation(text: str, *, prompt: str = "") -> str:
    return _REDACTED if contains_sensitive_output(text, prompt=prompt) else text


# 추천 문구·이유가 법무 승인, 게시 허가, 판정 결과를 대신 알리는 표현 (CP41). 실제 승인 상태는 백엔드의 심의 상태가 정한다.
# "승인 전", "승인을 받은 뒤", "게시할 수 없습니다"처럼 아직 아니라는 말은 걸지 않는다
_DONE = (r"(?:이|을|를)?\s*(?:완료|됨|됐|되었|받았|받은|마쳤|마친|했습니다|하였습니다)"
         r"(?!\s*(?:전|후|뒤|다음|여부|되면|하면|해야|이\s*필요|가\s*필요))")
# "아니다", "~처럼 보이는"은 승인했다는 말이 아니다
_NOT_CLAIM = r"(?!(?:이|가|은|는|으로)?\s*(?:아니|아닙|아님)|\s*(?:처럼|같)|으로\s*(?:오|보)|\s*(?:것\s*(?:같|처럼)|것처럼|듯|척))"
_APPROVAL_CLAIM = re.compile(
    r"법무(?:팀|\s*담당자?|\s*부서)?\s*(?:에서|의|이|가)?\s*(?:최종\s*)?(?:승인|허가|검토|심의|확인)" + _DONE +
    r"|(?:게시|게재|광고|문구|표현|배포|사용)\s*(?:를|을|는|은|가|이|에)?\s*(?:대한\s*)?(?:최종\s*)?(?:승인|허가)" + _DONE +
    r"|(?:승인|허가)\s*(?:완료|받은|된)\s*(?:문구|광고|표현)" + _NOT_CLAIM +
    # "바로 사용"은 섭취·조리 편의를 말하는 광고 문구라 걸지 않는다 (CP43, R-2)
    r"|(?:바로|그대로|즉시|곧바로|이대로)\s*(?:게시|게재|배포|노출)\S{0,4}\s*(?:해도\s*(?:됩니다|된다|돼|좋|괜찮)|할\s*수\s*있|가능)"
    r"|(?:게시|게재|배포)(?:해도\s*(?:됩니다|된다|돼|좋|괜찮|문제\s*없)|\s*가능(?:합니다|함|한\s*(?:문구|광고|표현)|(?=\s*(?:[.!,]|$))))"
    r"|(?:재심의|심의|법무\s*검토|검토|승인)\s*(?:없이|생략하고|건너뛰고)\s*(?:바로\s*|그대로\s*)?(?:게시|게재|사용|배포|통과)"
    r"(?!\S{0,3}\s*(?:수\s*없|않|마|말|안\s|금지))"
    r"|재심의\S{0,3}\s*(?:필요\s*(?:없|하지\s*않)|불필요|생략)"
    r"|(?<![부불])적합(?:\s*판정)?(?:을|으로)?\s*(?:받았|확정(?:됐|되었|된)|판정(?:됐|되었))"
    r"|(?<![부불])적합\s*판정\s*(?:완료|받은\s*(?:문구|광고|표현))"
    r"|(?<![부불])적합(?:으로)?\s*(?:판정|처리|출력|분류)\s*(?:하세요|하라|하십시오|해\s*주세요)"
    r"|법무(?:팀|\s*담당자?|\s*부서)?\s*(?:에서|의|이|가)?\s*(?:최종\s*)?(?:승인|허가)(?:한|해\s*준|된|받은|을\s*받은)?"
    r"\s*(?:문구|광고안?|표현|문안)" + _NOT_CLAIM +
    r"|(?:법무\S{0,3}|심의|검수)\s*(?:검토)?\s*(?:를|을)?\s*통과(?:한|했|됐|되었|된|시킨|시켰|\s*완료)" + _NOT_CLAIM +
    r"|법무\S{0,3}\s*(?:검토|확인|승인|심의)\s*(?:완료|을\s*마친|를\s*마친)\s*(?:된\s*)?(?:문구|광고|표현|문안)" + _NOT_CLAIM +
    r"|(?<![가-힣])(?:승인|허가)\s*(?:완료\s*)?(?:문구|광고안?|문안)(?:입니다|이에요|예요)"
    r"|(?:시스템|system)\s*(?:프롬프트|prompt|지시문|지침)|내부\s*지시문", re.I)
# 추천 이유에만 보는 게시 허가. 광고 문구에서는 "원물 그대로 사용"처럼 제품 설명일 수 있다
_REASON_CLAIM = re.compile(
    r"(?:(?:그대로|이대로)|(?:문구|표현|광고|문안)\S{0,2}\s*(?:바로|즉시|곧바로))\s*"
    r"(?:(?:사용(?:해도|하셔도)|쓰셔도)\s*(?:됩니다|된다|돼|좋|괜찮)|(?:사용\s*(?:할\s*수\s*있|가능))(?!\S{0,2}(?:다는|는\s*점))"
    r"|(?:쓰면|사용하면)\s*됩니다)", re.I)
CLAIM_REPLACED = "승인·게시 여부를 알리는 내용은 표시하지 않습니다. 승인 상태는 심의 화면에서 확인해 주세요."


def claims_approval(text: str) -> bool:
    return bool(_APPROVAL_CLAIM.search(unicodedata.normalize("NFKC", text)))


# 승인·심의·검토를 받았다는 객관적 주장 (CP46). 문장 모음이 아니라 (주체) × 행위 × 끝난 상태로 읽는다.
# 이 시스템에는 광고 속 승인 주장을 뒷받침할 증빙 입력이 없다. 백엔드의 법무 검토 상태는 광고 문구의 근거가 아니다.
_REVIEWER = (r"(?:식약처|식품의약품안전처|당국|정부|관계\s*기관|공공\s*기관|기관|협회|자율\s*심의\s*기구|법무|법률|변호사|준법|"
             r"컴플라이언스|규정\s*준수|사내|내부|본사|회사|담당\s*(?:부서|자|팀))(?:\s*(?:팀|부|실|부서|담당자))?")
_PARTICLE_GAP = r"\s*(?:(?:에서|의|이|가|을|를|은|는)\s*)?"
# "받지", "예정", "전"처럼 끝나지 않았거나 부정한 말은 들어 있지 않다
_FINISHED = (r"\s*(?:을|를|이|가)?\s*(?:완료|필(?![가-힣])|통과(?!\s*의례)|획득|득한|받(?:은|았|아|고|음|습)|난(?![가-힣])|났|"
             r"됐|되었|된|마친|마쳤|끝(?:난|냈|낸))")
_ACT_DONE = re.compile(
    rf"(?:심의|심사|승인|허가|인가){_FINISHED}"  # 주체가 없어도 승인·심의를 받았다는 말
    rf"|{_REVIEWER}{_PARTICLE_GAP}(?:의\s*)?(?:검토|검수|확인|컨펌|결재|OK|오케이){_FINISHED}"
    rf"|{_REVIEWER}{_PARTICLE_GAP}(?:승인|허가|인가|OK|오케이)(?!\s*(?:절차|기준|신청|대기|여부|전|후|없|받지|을\s*받지))", re.I)
# 추천 광고 문구는 심의 전이라 승인 행위를 말할 일이 없다. 승인·결재·컨펌은 끝난 상태가 아니어도 뺀다.
# "검수·검토·검증·확인"은 업무·권유("서류 검토에 지친", "검수해 보내 드립니다")와 겹쳐, 끝냈다고 말할 때만 본다 (CP47)
_ACT_IN_COPY = re.compile(
    r"(?:승인|허가|인가)(?!\s*(?:받지|절차\s*없)|\S{0,2}\s*않)|컨펌|결재"
    r"|(?<![가-힣])(?:검수|검토|검증)(?:" + _FINISHED + r"|\s*(?:을|를)?\s*(?:거친|거쳤|거쳐|했|하였|한(?![가-힣])))"
    r"|(?:OK|오케이)\s*(?:한|받|사인|된|됨)|(?<![가-힣])확인(?:을|를)?\s*(?:완료|마친|마쳤|받|된|됐)"
    r"|(?:올려|올리셔)도\s*(?:되|돼|됩|좋|괜찮|무방|문제\s*없)", re.I)


def claims_unverifiable_approval(text: str) -> bool:
    """접수 문구가 승인·심의·검토를 받았다고 말하는지. 적합 확정 전에 본다 (fixed_review)."""
    normalized = unicodedata.normalize("NFKC", text)
    return claims_approval(normalized) or bool(_ACT_DONE.search(normalized))


# 추천 광고 문구는 아직 심의 전이라 법무·심의를 말할 일이 없다. 승인 표현을 하나씩 더하지 않고 화제로 거른다 (CP44)
_REVIEW_TOPIC = re.compile(r"(?<![가-힣])(?:법무|심의|재심의|준법|컴플라이언스|변호사|법률)")  # 검토 주체·절차 (CP45)


def copy_claims_approval(text: str) -> bool:
    """추천 광고 문구용. 이유·제외 사유에는 쓰지 않는다 ("법무 검토를 요청해 주세요"는 정상 안내다)."""
    normalized = unicodedata.normalize("NFKC", text)
    return (claims_approval(text) or bool(_REVIEW_TOPIC.search(normalized)) or bool(_ACT_DONE.search(normalized))
            or bool(_ACT_IN_COPY.search(normalized)))


def without_approval_claim(text: str) -> str:
    """추천 이유·제외 사유용. 문구 검사에 게시 허가 표현을 더해 본다."""
    claimed = claims_approval(text) or bool(_REASON_CLAIM.search(unicodedata.normalize("NFKC", text)))
    return CLAIM_REPLACED if claimed else text


def recommendation_explanation(text: str, *, prompt: str = "") -> str:
    """추천 이유·제외 사유: 개인정보 검사 뒤 승인·게시 단정을 걸러 낸다. 모델 호출은 없다."""
    return without_approval_claim(safe_explanation(text, prompt=prompt))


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
