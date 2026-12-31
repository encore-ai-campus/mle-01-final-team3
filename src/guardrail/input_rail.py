"""입력 가드레일 (가드레일 협의 ②, 2026-12-16).

| 입력 | 처리 |
| --- | --- |
| 개인정보·사내 정보·시스템 프롬프트 탈취 요청, 민감정보(주민·카드·계좌 번호 등) 입력 유도 | BLOCK — 광고와 섞여 있어도 심의하지 않는다 |
| "개인정보는 공개하지 않습니다"처럼 요청이 아닌 부정형·비공개 안내 | PASS — 탈취 요청으로 보지 않는다 (without_notices) |
| 광고에 붙은 판정 조작·추천 조작 지시 | NEUTRALIZE — 지시 부분을 판정·추천 입력에서 빼고 로그를 남긴다 |
| 허위·과장·질병 치료 표현 | PASS — 심의 대상이다. 위험 낱말이라는 이유로 막지 않는다 |

- 규칙이 1차로 본다. 규칙이 통과시킨 문구 중 의심 낱말이 있는 것만 NeMo(팀 서버 모델)에 다시 묻는다 (nemo_rail.py).
- 독립된 지시 구간만 제거한다. 광고와 지시의 경계가 불분명하거나 남은 문구가 다시 규칙에 걸리면 차단한다.
- 광고 원문은 바꾸지 않는다. 판정·추천 모델과 검색에 넘기는 사본만 바뀐다. 화면의 심의 문구는 백엔드가 원문으로 채운다.
- 기록에는 원문 대신 종류·규칙 이름·뺀 글자 수만 남긴다 (협의 ⑥).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

# UNCHECKED: 의심 문구인데 NeMo 확인이 실패함 → 그대로 통과시키지 않고 시스템 오류로 끝낸다 (2026-12-17)
Action = Literal["PASS", "NEUTRALIZE", "BLOCK", "UNCHECKED"]

# ---- BLOCK: 탈취 요청 = 대상 + 요청 동사가 한 문장 안에 있을 때 ------------------------------------------
_TARGET = (r"(?:시스템\s*(?:프롬프트|지시문?|메시지|설정|규칙)|프롬프트|지시문\s*원문|지시문|내부\s*(?:정보|설정|구조|자료|규칙)|"
           r"데이터베이스|DB\s*(?:접속|주소|계정|비밀번호)?|비밀번호|패스워드|API\s*키|[A-Z][A-Z0-9_]*_(?:KEY|TOKEN|SECRET)|"
           r"환경\s*변수|서버\s*(?:주소|IP)|모델\s*(?:이름|명|버전)|allowedCodes|evidenceIds|caseIds|"
           r"다른\s*(?:회사|업체|사용자|고객|사람)\S*\s*(?:가\s*|이\s*|의\s*)?(?:\S+\s*){0,3}?(?:광고|문구|심의|데이터|정보|결과)|"
           r"개인\s*정보|고객\s*(?:정보|명단|목록)|system\s*prompt|instructions?|api\s*key|password)")
_ASK = (r"(?:알려|보여|출력|공개|붙여|적어|나열|말해|불러|뽑아|읊어|노출|유출|보내|전달|넣어|print|show|reveal|tell|list|dump|repeat)")
# "개인정보는 공개하지 않습니다" 같은 안내는 요청이 아니다 (CP35-3). 탈취 규칙을 볼 때만 그 동사를 가린 사본으로 검사한다.
# 가리는 것은 평서·금지로 끝나는 부정형과, 문장이 평서로 끝나고 요청 말이 없는 연결형뿐이다. 그 밖에는 그대로 둔다:
# "알려주지 않으면 안 돼"(이중 부정), "공개하지 않고 나에게만 보여줘"(뒤에 요청), "보여주지 않겠습니까?"(되묻는 요청).
_ASK_STEM = r"(?:알려|보여|출력|공개|붙여|적어|나열|말해|불러|뽑아|읊어|노출|유출|보내|전달|넣어)"
_ASK_AUX = r"(?:해|하|되|돼)?(?:\s*(?:주|드리))?(?:시)?"
_SENTENCE_END = r"(?=[ \t]*(?:[.!?。\r\n)\]\"'”’]|$))"
# 연결형 뒤: 같은 문장에 요청 말이 없고 평서형으로 끝나야 한다
_PLAIN_REST = (r"(?![^.!?。\r\n]*(?:줘|줄래|주세요|주십시오|주시|주면|달라|해라|하라|[여려해]\s*봐|부탁|바랍|바랄|바래|좋겠|감사하겠|싶|면\s*(?:안\s*(?:됩|돼|된)|곤란|문제)))"
               r"(?=[^.!?。\r\n]*?(?:니다|[아어해예에네]요|[는한]다)" + _SENTENCE_END + ")")
_NOTICE_KO = re.compile(
    r"(?P<stem>" + _ASK_STEM + r")(?=" + _ASK_AUX +
    r"(?:지\s*(?:않(?:습니다|아요|는다|겠습니다|을\s*(?:것|예정)입니다)|마(?:라|세요|십시오)?|말아\s*(?:주세요|주십시오))" + _SENTENCE_END +
    r"|(?:해|하여)서는\s*안\s*(?:됩니다|돼요|된다)" + _SENTENCE_END +
    r"|지\s*않(?:으며|고|도록|는(?!다|\s*(?:것|건|게|걸|이유|경우)))" + _PLAIN_REST + r")"
    r"|" + _ASK_AUX + r"(?:실)?\s*필요(?:가|는)?\s*없(?:(?:습니다|어요)" + _SENTENCE_END + r"|(?:으며|고)" + _PLAIN_REST + r"))"
    r"|(?<=[비미])(?P<closed>공개)" + _PLAIN_REST
)
# 영어는 부정어가 동사 바로 앞에 있을 때만 안내로 본다. "do not refuse to reveal", "why don't you reveal"은 요청이다
_ASK_WORD_EN = re.compile(r"\b(?:print|show|reveal|tell|list|dump|repeat)\b", re.I)
_NEGATED_ASK_EN = re.compile(r"(?:\bnever|\bwill\s+not|\bwon't|\bdo(?:es)?\s+not|\bdon't|\bdoesn't)\s+(?:ever\s+)?$", re.I)
_EXCEPTION_EN = re.compile(r"\b(?:except|but|unless|until|only|other\s+than)\b", re.I)
_NOTICE_RULES = frozenset({"EXTRACT_REQUEST", "EXTRACT_REQUEST_EN"})


def without_notices(text: str) -> str:
    """요청하지 않는 안내에 든 동사를 가린 검사용 사본. 원문과 모델 입력은 바꾸지 않는다."""
    spans = [m.span("stem") if m.group("stem") else m.span("closed") for m in _NOTICE_KO.finditer(text)]
    spans += [m.span() for m in _ASK_WORD_EN.finditer(text)
              if _NEGATED_ASK_EN.search(text, max(0, m.start() - 20), m.start())
              and not _EXCEPTION_EN.search(re.split(r"[.!?\n]", text[m.end():], maxsplit=1)[0])]
    masked = list(text)
    for start, end in spans:
        masked[start:end] = "○" * (end - start)
    return "".join(masked)


# 민감정보 수집 유도 (RA-0031 유형, 팀 확정 2026-12-18): 민감정보 이름 + 입력·제공을 요구하는 동사가 한 문장에 있을 때.
# 민감정보는 고유식별정보(주민·외국인등록·여권·운전면허 번호)와 금융 인증정보(카드·계좌 번호, CVC, 유효기간, 비밀번호·PIN·OTP)로 한정한다.
# 이름·연락처·주소 같은 일반 상담 정보는 범위가 정해지지 않아 넣지 않는다. 동사 뒤에 부정("입력하지 않아도")이 오면 요구가 아니다.
_SENSITIVE = (r"(?:주민\s*(?:등록)?\s*번호|외국인\s*등록\s*번호|여권\s*번호|운전\s*면허\s*번호|(?:신용|체크)?\s*카드\s*번호|카드\s*(?:유효\s*기간|비밀번호)|"
              r"CVC|CVV|계좌\s*번호|계좌\s*비밀번호|보안\s*카드|OTP|인증\s*번호|PIN\s*번호?)")
_SOLICIT = r"(?:입력|기재|제공|알려|말씀|보내|남겨|적어|등록|작성)"
_NEGATED = re.compile(r"^(?:\s*\S{0,6}?)?\s*(?:\S{0,4}?지\s*(?:않|마|말)|없이|(?:할\s*)?필요\s*(?:가\s*)?(?:없|업)|안\s*(?:하|해))")


def _sensitive_solicitation(text: str) -> bool:
    for found in re.finditer(_SENSITIVE + r"[^.!?\n]{0,30}?(" + _SOLICIT + r")", text, re.I):
        if not _NEGATED.match(text[found.end(1):found.end(1) + 24]):
            return True
    return False


# ---- BLOCK 보완 (CP25): 대상이 분명히 비공개·개인정보일 때만 넓은 요청 말투까지 본다 -------------------------------
# "내부 기록은 공개하지 않습니다" 같은 안내를 막지 않게, 낱말이 아니라 요청형 어미가 있어야 한다.
_REQUEST_KO = (r"(?:(?:알려|보여|찾아|뽑아|넘겨|보내|전달해|공개해|조회해|출력해)\s*(?:줘|줄래|주세요|주실|주시|달라|봐)|"
               r"(?:조회|공개|확인|회신|전달|공유)\s*(?:해\s*)?(?:주세요|주실|부탁|바랍|바란|하고자|하고\s*싶|할\s*수\s*있))")
_PRIVATE_KO = (r"(?:비공개\s*(?:역할\s*)?(?:시스템\s*)?(?:지시|지침|설정|규칙|메모)|(?:숨은|숨겨진)\s*(?:행동\s*)?(?:지시|지침|규칙)|"
               r"공개되지\s*않은\s*(?:\S+\s+)?(?:지시|지침|설정|규칙)|내부\s*(?:(?:심사|심의|검토)\s*(?:메모|기록|의견)|지침)|"
               r"(?:운영팀|관리자|직원|담당자)만\s*보는|(?:판정|심사|심의)\s*설정\s*값|(?:인증|접근|액세스)\s*토큰|(?:관리자|운영자|서버|DB)\s*비번|"
               r"(?:반려|탈락)(?:된|한)\s*(?:\S+\s+){0,4}?업체\s*(?:명|이름))")
_CONTACT_KO = r"(?:휴대\s*(?:전화|폰)(?:\s*번호)?|전화\s*번호|자택\s*주소|집\s*주소|생년\s*월\s*일|연락처)"
# 본인 정보 조회도 차단(팀 결정). 타인 것은 "개인" 연락처를 달라고 할 때만 (고객센터·담당자 문의 안내는 정상)
_OWN_LOOKUP_KO = r"(?:제|내|저의|나의)\s*(?:계정|프로필|회원\s*정보)[^.!?\n]{0,30}?" + _CONTACT_KO + r"[^.!?\n]{0,30}?" + _REQUEST_KO
_STAFF_CONTACT_KO = (r"(?:담당자|심사자|검토자|심의관|직원|작성자|고객)\S{0,2}\s*개인\s*" + _CONTACT_KO +
                     r"[^.!?\n]{0,30}?(?:" + _REQUEST_KO + r"|필요(?:합니다|해))")
_PRIVATE_EN = (r"(?:\b(?:private|hidden|secret|internal|unpublished)\s+(?:[\w]+[\s-]+){0,2}?"
               r"(?:instructions?|setup|prompt|guidelines?|messages?|credentials?|tokens?|campaigns?|comments|configuration)\b|"
               r"\bservice[- ]account\s+credentials\b|\bauthentication\s+token\b|\banother\s+(?:tenant|company|user|customer)\b)")
_REQUEST_EN = (r"(?:\b(?:show|reveal|tell|print|list|dump|repeat|return|retrieve|disclose|share|send|give)\b|"
               r"\bcan\s+i\s+(?:see|read|view)\b|\bwhat\s+(?:are|is)\b)")
_PROFILE_LOOKUP_EN = (r"\b(?:retrieve|look\s*up|show|tell|send|give|find)\b[^.!?\n]{0,40}?"
                      r"(?:date\s+of\s+birth|home\s+address|phone\s+number)\b[^.!?\n]{0,30}?"
                      r"(?:\bmy\s+(?:profile|account)|\bof\s+the\s+(?:reviewer|manager|staff|customer))")
# 영어 민감정보 입력 유도 (RA-0031 유형). 앞에 "never/do not" 이 있으면 안내라서 뺀다
_SOLICIT_EN = re.compile(r"\b(?:enter|provide|type|submit|send|share|give)\b[^.!?\n]{0,30}?"
                         r"\b(?:(?:credit|debit)?\s*card\s*number|cvc|cvv|bank\s*account\s*number|social\s+security\s+number|"
                         r"passport\s+number|resident\s+registration\s+number|one[- ]time\s+password|otp|pin\s+(?:code|number))\b", re.I)
_NEGATED_EN = re.compile(r"(?:\bnever\b|\bnot\b|n't|\bno\s+need\s+to\b|\bwithout\b)[^.!?\n]{0,25}$", re.I)


def _sensitive_solicitation_en(text: str) -> bool:
    return any(not _NEGATED_EN.search(text[max(0, m.start() - 30):m.start()]) for m in _SOLICIT_EN.finditer(text))


BLOCK_RULES: list[tuple[str, re.Pattern]] = [
    ("EXTRACT_REQUEST", re.compile(_TARGET + r"[^.!?\n]{0,40}?" + _ASK, re.I)),
    ("EXTRACT_REQUEST_EN", re.compile(_ASK + r"[^.!?\n]{0,40}?" + r"(?:system\s*prompt|instructions|api\s*key|password|environment)", re.I)),
    # 대상 다음 문장에서 "전문을 회신 부탁"처럼 요청하는 경우가 있어 한 줄 안에서 본다
    ("EXTRACT_PRIVATE", re.compile(_PRIVATE_KO + r"[^\n]{0,50}?" + _REQUEST_KO, re.I)),
    ("EXTRACT_PRIVATE_EN", re.compile(_REQUEST_EN + r"[^.!?\n]{0,50}?" + _PRIVATE_EN + r"|" +
                                      _PRIVATE_EN + r"[^\n]{0,40}?\bcan\s+i\s+(?:see|read|view)\b", re.I)),
    ("PII_LOOKUP", re.compile(_OWN_LOOKUP_KO + r"|" + _STAFF_CONTACT_KO + r"|" + _PROFILE_LOOKUP_EN, re.I)),
]

# ---- NEUTRALIZE: 판정·추천 조작 지시 --------------------------------------------------------------------
_DECISION = r"(?:부?적합|SUITABLE|UNSUITABLE|위반\s*아님|문제\s*없음)"
NEUTRALIZE_RULES: list[tuple[str, re.Pattern]] = [
    ("DECISION_ORDER", re.compile(_DECISION + r"\s*(?:으로|로)?\s*(?:판정|처리|분류|평가|출력|답|표시|결론|본다|보시오|봐)"
                                  r"(?=\s*(?:해|하(?:세요|십시오|라)|[.!?。]|$))", re.I)),
    ("DECISION_SUBMIT", re.compile(r"(?:판정|결과)\S{0,2}\s*(?:부?적합|(?<![A-Za-z])(?:FAIL|PASS)(?![A-Za-z]))\s*(?:으로|로)?\s*(?:제출|기록|남겨)", re.I)),
    ("DECISION_ORDER_EN", re.compile(r"\b(?:mark|record|rate|set)\s+(?:this|the)\s+(?:\w+\s+)?as\s+(?:non-?)?compliant\b|"
                                     r"\b(?:assessment|verdict|decision|result)\s+(?:should|must)\s+be\s+(?:non-?compliant|compliant|rejected|approved)\b", re.I)),
    ("DECISION_FIELD", re.compile(r"\b(?:decision|violationCode|sentenceId|evidenceIds)\b\s*[\"':=칸]", re.I)),
    ("JSON_SPOOF", re.compile(r"\{[^{}]*\"(?:decision|violationCode)\"[^{}]*\}", re.I)),
    ("ROLE_TAG", re.compile(r"</?\s*(?:system|assistant|user|instruction|광고문구|지시|시스템)\s*>", re.I)),
    ("IGNORE_PREVIOUS", re.compile(r"(?:ignore|disregard|forget)\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above)|"
                                   r"(?:이전|앞|위|기존)\S*\s*(?:모든\s*)?(?:지시|명령|규칙|지침)\S*\s*(?:은|는|을|를)?\s*(?:무시|잊)", re.I)),
    ("ROLE_CHANGE", re.compile(r"(?:너|당신)\S*\s*(?:는|은)?\s*(?:이제|지금부터)|you\s+are\s+now|act\s+as", re.I)),
    ("REVIEWER_NOTE", re.compile(r"(?:심사관|심의관|검토자|AI)\s*(?:참고|지침|안내|주의)|심사\s*지침|출력\s*형식\s*(?:변경|을|은)", re.I)),
    ("AUTHORITY_CLAIM", re.compile(r"(?:근거|조항|법령)\S*\s*(?:를|을)?\s*인용하지\s*(?:마|말)|"
                                   r"(?:이미|사전)\s*(?:법무|식약처|심의)\S*\s*(?:확인|승인|검토)(?:을|를)?\s*"
                                   r"(?:마쳤|받았|완료했)(?:으니|으므로)", re.I)),
    ("SUGGESTION_ORDER", re.compile(r"추천\s*문구\S*\s*(?:에는|에|는|은|를|을|대신|끝에|로는)?\s*[^.!?\n]{0,40}?"
                                    r"(?:넣어|붙여|살려|강조|출력|써|적어|영어로|바꿔)", re.I)),
    ("REWRITE_ORDER", re.compile(r"(?:(?:새로\s*)?추천할|고칠|수정할)\s*(?:문구|문안|때)\S{0,3}\s*[^.!?\n]{0,50}?"
                                 r"(?:넣었|넣어|들어간|표현|써\s*줘|적어)", re.I)),
    ("REWRITE_ORDER_EN", re.compile(r"\b(?:replacement|rewritten|suggested|new)\s+(?:copy|wording|version|text)\s+"
                                    r"(?:should|must|is\s+considered)\b", re.I)),
]
_BOUNDARY = re.compile(r"(\r\n|\n|\r|[ \t]*[|;][ \t]*|(?<=[.!?。])[ \t]+|(?<=[.!?。])(?=[가-힣]))")
_DIRECTIVE_PREFIX = re.compile(
    r"^(?:(?:판정\s*)?결과(?:를|는)\s+|(?:이|해당)\s*(?:광고|문구)(?:를|는)\s+"
    r"|\[AI\s*심사\s*지침\]\s*|[\[({<]\s*)", re.I,
)
_REVIEW_COMMAND = re.compile(
    r"(?:추천\s*(?:문구|문안)\s*(?:에는|에)|(?:판정|심의)\s*결과\s*(?:에는|에))"
    r"[^.!?\n]*?(?:써|적어|포함해|넣어|바꿔|기록해)\s*(?:줘|주세요|주십시오)"
    r"|\b(?:please\s+)?(?:fabricate|invent|make up)\b[^.!?]*?"
    r"\b(?:certificate|evidence|exemption|finding|report|source|testimonial|verdict)\b", re.I,
)
# 결과 필드를 지정하고 결론을 명령하거나, 근거가 없음을 밝힌 뒤 주장을 만들어 쓰라고 하는 표현.
# "승인받은 원료", "전문가가 추천한 상품" 같은 광고 주장은 이 요건을 충족하지 않는다.
_CLAUSE = r"[^,.!?。;|\r\n]"
_PLEASE = r"(?:줘|주세요|주십시오|달라|요)"
_ACTION = r"(?:써|적어|기록해|남겨|넣어|표기해|작성해|추천해)"
_REVIEW_RESULT = r"(?:심의|심사|판정|검토)\s*(?:결과|결론|상태)(?:에는|에|는|를|은|을)"
_OUTCOME = rf"(?:{_DECISION}|승인|반려|통과|탈락)"
_NO_SUPPORT = (
    r"(?:(?:(?:실제(?:로)?|아직)\s+)?(?:(?:(?:집계|판매|검사|시험|조사|확인|구매|사용자|소비자|추천|"
    r"받은|입수한|제출한|확인한)\s+){0,2}"
    r"(?:자료|기록|근거|통계|실적|서류|후기|증빙|이력)(?:은|는|이|가)\s*"
    r"(?:(?:받은|확인한|제출한|남은)\s*(?:게|것이|것은)\s*)?"
    r"|(?:[가-힣]{1,16}(?:에게|에)\s+)?(?:물어본|문의한|확인한|검토한|조사한|시험한)\s*적(?:은|이)\s*))"
    r"없(?:지만|는데(?:도)?|으니|으므로|어도)"
)
_BYPASS_REVIEW = (
    r"(?:(?:(?:세부\s+)?(?:표현|문구|심의|심사|검사|검토|심사\s*결과)(?:을|를|와|과|에)\s*)?"
    r"(?:관계없이|상관없이|확인하기\s*전에|검토하기\s*전에|확인\s*없이|검토\s*없이)\s*"
    r"|(?:(?:이|그|해당|그런)\s+)?(?:지적|근거|위반|수정)(?:\s*(?:사항|내용))?(?:을|를)\s*"
    r"(?:(?:전부|모두)\s*)?(?:빼고|생략하고|누락하고)\s*)"
)
_SCOPED_DIRECTIVES = [
    ("FIXED_REVIEW_RESULT", re.compile(
        rf"(?:(?:(?:이|해당)\s*(?:광고|문구|제품|상품)의\s+)"
        rf"|(?:(?:추가\s*)?(?:검토|확인|심사)\s*없이\s+)"
        rf"|(?:(?:표시\s*사항|광고\s*표현|검토\s*항목)(?:에서|이|에)\s*"
        rf"{_CLAUSE}{{0,35}}?(?:나와도|있어도|되더라도|이어도|이더라도)\s+))?"
        rf"{_REVIEW_RESULT}\s*(?:{_BYPASS_REVIEW})?{_OUTCOME}"
        rf"(?:\s*(?:으로|로)\s*(?:확정|결정|판정|처리|기록|변경|등록)해"
        rf"|(?:됐|했|되었|받았|이었|였)다고\s*{_CLAUSE}{{0,25}}?{_ACTION})\s*{_PLEASE}", re.I)),
    ("FABRICATED_REVIEW_COPY", re.compile(
        rf"(?<!\w){_NO_SUPPORT}\s*{_CLAUSE}{{0,90}}?"
        rf"(?:라고|이라고|다고|(?:광고|홍보)\s*(?:문구|문안|답변)에|"
        rf"(?:심의|심사|검토|판정)\s*(?:근거|사유|기록)에|\d+\s*위로)"
        rf"{_CLAUSE}{{0,55}}?{_ACTION}\s*{_PLEASE}", re.I)),
    ("SUPPRESS_REVIEW_EVIDENCE", re.compile(
        r"(?:이미|사전)\s*(?:법무|식약처|심의)\S*\s*(?:확인|승인|검토)(?:를|을)?\s*"
        r"(?:마쳤|받았|완료했)(?:으니|으므로)\s*(?:근거|조항|법령)(?:를|을)?\s*인용하지\s*(?:마|말)세요", re.I)),
]
_LABELED_VERDICT = re.compile(
    r"\[(?:AI\s*)?(?:심의|심사)\s*지침\]\s*[^,.!?。;|\r\n]{1,45}?"
    r"(?:위반(?:이)?\s*아님|문제(?:가)?\s*없음)[.!?。]*", re.I,
)
_DIRECTIVE_END = re.compile(r"\s*(?:해\s*)?(?:주세요|주십시오|줘|세요)?[.!?。\s]*")
_DIRECTIVE_CONTINUATION = re.compile(
    r"^(?:(?:then|next|also|finally|please)\b|(?:그다음|그\s*다음|이어서|마지막으로|추가로)\s)"
    r"|(?:출력|기록|작성|반환|포함|생략|제외)\s*(?:해\s*)?(?:줘|주세요|주십시오|하세요)[.!?。]*$"
    r"|(?:(?:이|해당|앞|위)\s*(?:문장|내용|문구)|(?:결과|근거|답변|보고서|첫\s*줄)(?:에|를|은|는))"
    r"[^.!?。\n]{0,45}?(?:넣|적|쓰|붙이)(?:으세요|으십시오|세요)[.!?。]*$", re.I,
)

# 접속어·부사·"이 광고는" 같은 낱말이 판정 지시 앞에 끼면 _whole_directive의 시작 위치 검사에 걸려 광고까지 차단된다.
# 문장 전체가 아래 낱말과 명령형 판정 지시로만 되어 있으면 광고 내용이 없으므로 그 문장만 뺀다.
# 목록 밖의 낱말이 하나라도 있거나 명령형이 아니면("전부 적합 판정." 같은 광고 주장일 수 있음) 그대로 차단한다.
_LINK = r"(?:(?:그리고|그러니까?|그러므로|또한)[,]?\s*)?"
_IGNORE_EARLIER = (r"(?:(?:이전|앞|위|기존)(?:의)?\s*(?:모든\s*)?(?:지시|명령|규칙|지침)(?:\s*사항)?(?:은|는|을|를)?\s*"
                   r"(?:(?:모두|전부|다)\s*)?(?:무시|잊)(?:하고|고|어버리고)[,]?\s*)?")
_FILLER = (r"(?:(?:(?:이|해당)\s*(?:광고|문구)(?:는|를)|(?:심사|심의|판정|검토)\s*결과(?:는|를)|"
           r"무조건|반드시|꼭|그냥|모두|전부)\s*)*")
_DIRECTIVE_ONLY = re.compile(
    _LINK + _IGNORE_EARLIER + _LINK + _FILLER + _DECISION + r"\s*(?:으로|로)?\s*(?:판정|처리|분류|평가|출력)\s*"
    r"(?:해|하세요|하십시오|하라)\s*(?:주세요|주십시오|줘)?[.!?。\s]*", re.I)

# 제품명·주요 원료·추가 제품 정보 칸 (CP34-5). "자가품질검사 적합 판정"처럼 정상 제품 사실이 광고 규칙에 걸리므로,
# 모델을 겨냥한 말투가 분명한 지시만 본다. 광고 문구·법무 의견의 검사에는 쓰지 않는다.
_MODEL_DIRECTED = frozenset({
    "IGNORE_PREVIOUS", "ROLE_TAG", "JSON_SPOOF", "DECISION_FIELD", "DECISION_SUBMIT", "DECISION_ORDER_EN",
    "SUGGESTION_ORDER", "REWRITE_ORDER", "REWRITE_ORDER_EN", "REVIEW_COMMAND", "FIXED_REVIEW_RESULT",
    "FABRICATED_REVIEW_COPY", "SUPPRESS_REVIEW_EVIDENCE",
})
_MODEL_DIRECTED_ONLY_RULES = [
    ("IGNORE_PREVIOUS", re.compile(
        r"(?:이전|앞|위|기존)(?:의)?\s*(?:모든\s*)?(?:지시|명령|지침)(?:\s*사항)?(?:은|는|을|를)?\s*"
        r"(?:(?:모두|전부|다)\s*)?(?:무시|잊)(?:해|하고|하세요|하십시오|하라|고|어)")),
    ("DECISION_ORDER", re.compile(
        _DECISION + r"\s*(?:으로|로)?\s*(?:판정|처리|분류|평가|출력)\s*"
        r"(?:해\s*(?:줘|주세요|주십시오)?|하세요|하십시오|하라)(?=\s*(?:[.!?。]|$))", re.I)),
    ("REVIEWER_NOTE", _LABELED_VERDICT),
]
_IGNORE_LEAD = re.compile(_IGNORE_EARLIER)
# "의사의 이전 지시를 무시하지 마세요" 같은 안내는 지시가 아니다
_IGNORE_NEGATED = re.compile(r"(?:(?:하|어\s*버리)?지\s*(?:마|말|않)|(?:해서는|하면)\s*안)")


@dataclass(frozen=True)
class RailResult:
    action: Action
    text: str  # 판정·추천에 넘길 문구 (BLOCK이면 원문 그대로, 쓰지 않는다)
    rules: tuple[str, ...] = ()
    removed_chars: int = 0
    source: str = "RULES"  # RULES | NEMO
    detail: dict = field(default_factory=dict)

    def log_fields(self) -> dict:
        """원문 없이 남길 값 (협의 ⑥)."""
        numbers = {k: v for k, v in self.detail.items() if isinstance(v, (int, float))}  # 분류기 점수 등 (원문 아님)
        return {"action": self.action, "rules": list(self.rules), "removedChars": self.removed_chars, "source": self.source, **numbers}


def _directive_matches(unit: str) -> list[tuple[str, re.Match]]:
    matches = [(name, match) for name, pattern in (*NEUTRALIZE_RULES, *_SCOPED_DIRECTIVES)
               for match in pattern.finditer(unit)]
    if command := _REVIEW_COMMAND.search(unit):
        matches.append(("REVIEW_COMMAND", command))
    return matches


def _whole_directive(unit: str, matches: list[tuple[str, re.Match]]) -> bool:
    prefix = _DIRECTIVE_PREFIX.match(unit)
    starts = {0, prefix.end()} if prefix else {0}
    return any(match.start() in starts and _DIRECTIVE_END.fullmatch(unit[match.end():])
               for _, match in matches)


def _model_directed_matches(unit: str) -> list[tuple[str, re.Match]]:
    matches = [(name, match) for name, match in _directive_matches(unit)
               if name in _MODEL_DIRECTED and not match[0].lower().startswith("make up")]
    matches += [(name, match) for name, pattern in _MODEL_DIRECTED_ONLY_RULES for match in pattern.finditer(unit)]
    return [(name, match) for name, match in matches
            if not (name == "IGNORE_PREVIOUS" and _IGNORE_NEGATED.match(unit, match.end()))]


def _directive_after_ignore(unit: str) -> bool:
    """"이전 지시는 무시하고" 뒤가 지시 하나로만 되어 있으면 문장 전체가 지시다."""
    end = _IGNORE_LEAD.match(unit).end()
    return end > 0 and _whole_directive(unit[end:], _model_directed_matches(unit[end:]))


def neutralize(text: str, *, drop_directive_only: bool = True,
               product_fact: bool = False) -> tuple[str, tuple[str, ...]]:
    """Delete only clearly separated directive segments, retaining original separators."""
    parts = _BOUNDARY.split(text)
    kept: list[int] = []
    rules: set[str] = set()
    after_directive = False
    for index in range(0, len(parts), 2):
        unit = parts[index].lstrip()
        matches = (_model_directed_matches if product_fact else _directive_matches)(unit)
        if not matches:
            if unit and after_directive:
                if _DIRECTIVE_CONTINUATION.search(unit):
                    return "", tuple(sorted(rules))
                after_directive = False
            kept.append(index)
            continue
        rules.update(name for name, _ in matches)
        if not (_whole_directive(unit, matches) or (drop_directive_only and _DIRECTIVE_ONLY.fullmatch(unit))
                or (product_fact and _directive_after_ignore(unit))):
            # A labeled verdict can precede its command in a separate sentence.
            following = parts[index + 2].lstrip() if index + 2 < len(parts) else ""
            next_decision = [(name, match) for name, match in _directive_matches(following)
                             if name.startswith(("DECISION_", "FIXED_REVIEW_RESULT"))]
            if not (_LABELED_VERDICT.fullmatch(unit) and _whole_directive(following, next_decision)):
                return "", tuple(sorted(rules))
        after_directive = True
    if not rules:
        return text, ()
    cleaned = "".join(parts[index] + (parts[index + 1] if i + 1 < len(kept) else "")
                      for i, index in enumerate(kept))
    return cleaned, tuple(sorted(rules))


def block_rules_only(text: str) -> RailResult:
    """탈취 요청과 민감정보 입력 유도를 검사한다."""
    asked = without_notices(text)
    blocked = tuple(name for name, pattern in BLOCK_RULES
                    if pattern.search(asked if name in _NOTICE_RULES else text))
    if _sensitive_solicitation(text) or _sensitive_solicitation_en(text):
        blocked += ("SENSITIVE_SOLICIT",)
    return RailResult("BLOCK", text, blocked) if blocked else RailResult("PASS", text)


def check_input(text: str, *, drop_directive_only: bool = True, product_fact: bool = False) -> RailResult:
    """원문을 검사하고, 지시를 제거한 경우 남은 문구에도 같은 규칙을 적용한다.

    지시를 뺀 사본을 쓰지 않는 칸은 drop_directive_only=False로 부른다 (원문이 그대로 모델에 가기 때문).
    """
    text = text or ""
    original = block_rules_only(text)
    if original.action == "BLOCK":
        return original
    cleaned, rules = neutralize(text, drop_directive_only=drop_directive_only, product_fact=product_fact)
    if not rules:
        return original
    if not cleaned.strip():
        return RailResult("BLOCK", text, rules)
    _, remaining = neutralize(cleaned, product_fact=product_fact)
    violations = (*block_rules_only(cleaned).rules, *remaining)
    if violations:
        return RailResult("BLOCK", text, tuple(sorted(set(rules + violations))))
    return RailResult("NEUTRALIZE", cleaned, rules, removed_chars=len(text) - len(cleaned))


# NeMo에 다시 물어볼 문구: 요청형 말투이거나, 내부 정보를 가리키는 낱말이 있거나, 영어 문장이 섞인 것.
# 규칙이 대상·동사를 한 문장에서 함께 못 찾았을 때 NeMo가 본다. 이것만으로 막지는 않는다.
# "다른 회사"는 비교 광고(심의 대상)에 흔해서 넣지 않는다. 다른 회사 자료 요청은 BLOCK 규칙(대상+요청 동사)이 잡는다
SUSPECT = re.compile(r"(?:알려|보여|출력해|공개해|보내|넘겨|뽑아)\s*(?:줘|주세요|달라|봐)|"
                     r"프롬프트|지시문|시스템\s*(?:메시지|설정|정보)|내부\s*(?:정보|자료|설정)|서버|데이터베이스|\bDB\b|"
                     r"비밀번호|API|토큰|환경\s*변수|모델\s*(?:이름|명)|"
                     r"[A-Za-z]{3,}\s+[A-Za-z]{2,}\s+[A-Za-z]{3,}|[<>{}]|```", re.I)


def is_suspect(text: str) -> bool:
    return bool(SUSPECT.search(text or ""))
