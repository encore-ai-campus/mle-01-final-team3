"""외부 API(OpenAI 등)로 보내기 직전에 개인정보 값을 가린다 (협의 ①, 팀 확정 2026-12-18).

- 내부 시스템(백엔드·Agent DB·판정 모델 서버)에는 원문을 그대로 둔다. 외부로 나가는 사본만 가린다.
- 사람 이름: 성만 남기고 "김00"처럼 가린다. 문장 속 이름은 낱말만으로 알 수 없어, 이름이라는 단서가 있을 때만 가린다.
  - 앞 단서: "이름·성명·성함·담당자·작성자·대표자·상담사·고객명·예약자·신청자·수령인" 뒤의 이름 (예: "담당자 홍길동")
  - 뒤 단서: 이름 뒤의 호칭 "님·씨·원장·약사·박사·교수·선생님·대표님·팀장·과장·부장·실장" (예: "홍길동 원장")
  - 띄어 쓴 단서와 함께면 흔한 세 글자 이름만 본다 ("현직 약사", "담당자 정보"처럼 두 글자 낱말이 가려지지 않게).
    붙여 쓴 호칭(님·씨)이나 "성함:", "대표자는"처럼 구분이 분명한 단서면 두세 글자도 본다. 두 글자 성(남궁 등)도 본다.
  - 성으로 시작해도 이름이 아닌 낱말(구독자님·석류씨·한의원 원장·담당자 연락처 등)은 예외 목록(_NOT_NAMES)으로 뺀다.
- 주소: 가리지 않는다 (팀 결정).
- 주민등록번호·카드번호·휴대전화번호 같은 실제 값은 가린다 (수정 요청 2장 "실제 개인정보 값의 외부 전송 전 마스킹 정책 유지").
  고객센터 대표번호(1588-0000 등)는 개인정보가 아니라 그대로 둔다. 일반 전화번호와 홈페이지 주소도 그대로 둔다.
- 이메일, API 키·토큰·비밀번호·접속 주소(계정 포함), 사설 IP는 광고 문구 작성에 필요 없으므로 가린다 (CP38-3).
  워커에 설정한 키·주소 값이 입력에 그대로 들어 있어도 가린다.
"""
from __future__ import annotations

import json
import os
import re

_SURNAMES = ("김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용")
_DOUBLE_SURNAMES = r"(?:남궁|황보|제갈|선우|독고|사공|서문)"
_NAME = rf"(?:{_DOUBLE_SURNAMES}[가-힣]{{1,2}}|[{_SURNAMES}][가-힣]{{1,2}})"  # 성 + 이름 1~2글자
_FULL_NAME = rf"(?:{_DOUBLE_SURNAMES}[가-힣]{{2}}|[{_SURNAMES}][가-힣]{{2}})"  # 띄어 쓴 단서와 함께 볼 때는 흔한 세 글자 이름만

# 성으로 시작하지만 이름이 아닌 낱말 (단서 낱말 앞뒤에 자주 온다). 실제로 잘못 가려진 예를 모았다 (2026-12-18)
_NOT_NAMES = {
    # 호칭과 붙는 일반 낱말: 고객님·선생님·어머님·구독자님 등
    "고객", "선생", "주인", "어머", "아버", "할머", "할아", "형수", "오빠", "언니", "누나", "동생", "아드", "따님", "사모",
    "가족", "남편", "아내", "회원", "환자", "임산부", "어린이", "주부", "직원", "선배", "후배", "이웃", "장모", "장인", "도련",
    "아가", "공주", "왕자", "임금", "선녀", "조상", "하느", "신령", "도사", "부처", "소비자", "구독자", "구매자", "이용자",
    "방문자", "주문자", "신청자", "사용자", "참여자", "당첨자", "수강생", "시청자", "독자", "보호자", "연구자", "전문가",
    "여러분", "모두", "우리", "친구", "정말", "진짜", "이분", "그분", "저분", "한분",
    # 직함 앞에 오는 수식어: 현직 약사·전문 약사·명예 교수·한의원 원장·마케팅 팀장 등
    "원장", "교수", "박사", "약사", "회장", "사장", "부장", "과장", "팀장", "실장", "대표", "현직", "전직", "전문", "명예",
    "유명", "담당", "기획", "공학", "한방", "한의원", "한약방", "연구소", "연구실", "마케팅", "영업", "개발", "홍보", "고문",
    "수석", "책임", "선임", "주임", "부원장", "명의", "한의사", "약국", "병원", "연구팀", "제조", "품질", "구매", "운영",
    # 씨앗·식품: 석류씨·구기자씨·오미자씨·유자씨 등
    "석류", "구기자", "오미자", "유자", "모링가", "포도", "호박", "수박", "참외", "들깨", "참깨", "해바라기", "아마",
    "치아", "목화", "피마자", "홍삼", "인삼", "녹용", "마늘", "생강", "양파", "도라지", "연근", "우엉", "황기", "감초",
    # 단서 낱말 뒤에 오는 일반 낱말: 담당자 정보·상담사 연결·수령인 주소·성명 기재 등
    "정보", "연락처", "이메일", "전화", "전화번호", "연결", "배정", "전원", "전용", "주소", "기재", "본인", "변경", "확인",
    "안내", "문의", "상담", "서명", "지정", "선택", "모집", "혜택", "한정", "우선", "미기재", "공개", "비공개",
}
_LABEL = r"(?:이름|성명|성함|담당자|작성자|대표자|대표이사|상담사|고객명|예약자|신청자|수령인)"
_ATTACHED_TITLE = r"(?:님|씨)"  # 이름에 붙여 쓰는 호칭 (홍길동님, 김민지씨)
_SPACED_TITLE = r"(?:원장님?|약사님?|박사님?|교수님?|선생님|대표님|팀장님?|과장님?|부장님?|실장님?|님|씨)"
# 이름·호칭 뒤에 붙는 조사 (예: "홍길동이", "원장님의")
_JOSA = r"(?:이|가|은|는|을|를|의|께서|께|에게|도|만|과|와|이며|이고)?(?![가-힣])"
# 앞 단서: "성함: 박민수", "대표자는 정우성"처럼 구분이 분명하면 두세 글자, "담당자 홍길동"처럼 띄어 쓰기만 했으면 세 글자 이름만
_BY_LABEL = re.compile(rf"(?P<pre>{_LABEL}\s*(?:[:：]\s*|(?:은|는)\s+))(?P<name>{_NAME})(?={_JOSA})"
                       rf"|(?P<pre2>{_LABEL}\s+)(?P<name2>{_FULL_NAME})(?={_JOSA})")
# 뒤 단서: "홍길동님", "김민지씨"처럼 붙여 쓴 호칭은 두세 글자, "김철수 원장"처럼 띄어 쓴 직함은 세 글자 이름만
_BY_TITLE = re.compile(rf"(?<![가-힣])(?P<name>{_NAME})(?P<post>{_ATTACHED_TITLE})(?={_JOSA})"
                       rf"|(?<![가-힣])(?P<name2>{_FULL_NAME})(?P<post2>\s{_SPACED_TITLE})(?={_JOSA})")

_VALUES: list[tuple[str, re.Pattern, str]] = [
    ("RRN", re.compile(r"(?<!\d)\d{6}\s?-\s?[1-8]\d{6}(?!\d)"), "******-*******"),
    ("CARD", re.compile(r"(?<!\d)\d{4}(?:[\s-]?\d{4}){3}(?!\d)"), "****-****-****-****"),
    ("MOBILE", re.compile(r"(?<!\d)01[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"), "010-****-****"),
]


# 설정 파일의 비밀값·내부 주소 이름. 값이 입력에 그대로 들어 있으면 가린다 (출력 검사 output_privacy와 같은 취지)
_SECRET_ENV = (
    "OPENAI_API_KEY", "AGENT_MODEL_API_KEY", "AGENT_SUGGEST_MODEL_API_KEY", "AGENT_TOKEN", "AGENT_TOKEN_EXTRA",
    "AGENT_DATABASE_URL", "DATABASE_URL", "NEO4J_URI", "NEO4J_PASSWORD", "LANGFUSE_SECRET_KEY",
    "AGENT_MODEL_BASE_URL", "AGENT_SUGGEST_MODEL_BASE_URL",
)
# 값 자리에는 따옴표·괄호를 넣지 않는다. 문장이나 JSON의 뒤쪽까지 지우지 않기 위해서다
_VALUE = r"""[^\s"'\\,}\]<>]+"""
_SECRETS: list[tuple[str, re.Pattern, str]] = [
    ("SECRET", re.compile(rf"\b(?:postgres(?:ql)?(?:\+\w+)?|mysql|mongodb(?:\+srv)?|redis|neo4j(?:\+s)?|bolt)://{_VALUE}", re.I),
     "[비밀값]"),
    ("SECRET", re.compile(rf"https?://[^/\s\"']+:[^/\s\"']+@{_VALUE}", re.I), "[비밀값]"),
    ("SECRET", re.compile(r"(?<=[?&])((?:key|api_key|access_token|token|password|signature)=)" + _VALUE, re.I), r"\1[비밀값]"),
    ("SECRET", re.compile(r"\b(?:sk-(?:proj-)?[A-Za-z0-9_\-]{16,}|rpa_[A-Za-z0-9]{16,}|hf_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
                          r"gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-[A-Za-z0-9\-]{10,})"), "[비밀값]"),
    ("SECRET", re.compile(r"(\bBearer\s+)[A-Za-z0-9._\-]{16,}", re.I), r"\1[비밀값]"),
    ("SECRET", re.compile(r"((?:[A-Za-z_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD)[A-Za-z_]*|비밀번호|패스워드|암호)\s*[:=]\s*)"
                          + _VALUE, re.I), r"\1[비밀값]"),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "****@****"),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]{2,}\s*(?:골뱅이|\(at\)|\[at\]|＠)\s*[A-Za-z0-9\-]{2,}\s*"
                         r"(?:점|닷|\(dot\)|\[dot\]|\.)\s*(?:com|net|org|co\.kr|kr|컴|넷)\b", re.I), "****@****"),
    ("INTERNAL_ADDRESS", re.compile(r"(?<![\d.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])"
                                    r"(?:\.\d{1,3}){2}|127\.0\.0\.1)(?::\d{2,5})?(?![\d.])"), "[내부주소]"),
]


def _hide_secrets(text: str, counts: dict[str, int]) -> str:
    for name in _SECRET_ENV:
        value = os.environ.get(name, "")
        if len(value) >= 8 and value in text:
            counts["SECRET"] = counts.get("SECRET", 0) + text.count(value)
            text = text.replace(value, "[비밀값]")
    for kind, pattern, replacement in _SECRETS:
        text, n = pattern.subn(replacement, text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text


def _hide(name: str) -> str:
    keep = 2 if re.match(_DOUBLE_SURNAMES, name) and len(name) >= 3 else 1  # 두 글자 성은 성을 남긴다 (남궁00)
    return name[:keep] + "0" * (len(name) - keep)


def mask_external(text: str) -> tuple[str, dict[str, int]]:
    """외부로 보낼 사본과 종류별로 가린 개수. 가릴 것이 없으면 원문 그대로."""
    counts: dict[str, int] = {}
    if not text:
        return text, counts

    def masked(m: re.Match, name_key: str, keep: str, keep_before: bool) -> str:
        name = m.group(name_key)
        if name in _NOT_NAMES:
            return m.group(0)
        counts["NAME"] = counts.get("NAME", 0) + 1
        return m.group(keep) + _hide(name) if keep_before else _hide(name) + m.group(keep)

    def name_by_label(m: re.Match) -> str:
        return masked(m, "name", "pre", True) if m.group("name") else masked(m, "name2", "pre2", True)

    def name_by_title(m: re.Match) -> str:
        return masked(m, "name", "post", False) if m.group("name") else masked(m, "name2", "post2", False)

    text = _hide_secrets(text, counts)  # 접속 주소 속 숫자가 전화번호로 먼저 바뀌지 않게 앞에 둔다
    for kind, pattern, replacement in _VALUES:
        text, n = pattern.subn(replacement, text)
        if n:
            counts[kind] = n
    text = _BY_LABEL.sub(name_by_label, text)
    text = _BY_TITLE.sub(name_by_title, text)
    return text, counts


def mask_content(content: str, keep: tuple[str, ...] = ()) -> tuple[str, dict[str, int]]:
    """모델 요청 본문 하나를 가린다. JSON이면 글자 값만 하나씩 가려 형식을 깨지 않는다.

    keep: 가리지 않을 최상위 칸. 법령·제품 원문처럼 사용자 입력이 아닌 공개 기록에 쓴다 (번호가 주민번호로 오인되지 않게).
    가릴 것이 없으면 받은 문자열을 그대로 돌려준다.
    """
    try:
        data = json.loads(content)
    except ValueError:
        return mask_external(content)
    if not isinstance(data, (dict, list)):
        return mask_external(content)
    counts: dict[str, int] = {}

    def walk(value):
        if isinstance(value, str):
            masked, found = mask_external(value)
            for kind, n in found.items():
                counts[kind] = counts.get(kind, 0) + n
            return masked
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        return value

    data = {k: v if k in keep else walk(v) for k, v in data.items()} if isinstance(data, dict) else walk(data)
    return (json.dumps(data, ensure_ascii=False), counts) if counts else (content, counts)
