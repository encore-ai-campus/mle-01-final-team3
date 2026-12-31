"""T3.1 규칙 개선 후보. 운영 코드가 아니다. 법령 판정(효능·질병·체험)은 다루지 않는다.

탐지   detect(text)                  → 제품 주장 구간 (판정하지 않는다)
증빙   verify(claim, ...)            → SUPPORTED / UNSUPPORTED / RA_PENDING
해제   release_spans(text)           → 원료로 읽지 않아도 되는 낱말 구간 (먹는 법·감각 표현)
"""
import re
from dataclasses import dataclass

from fvsrc.guardrail.grounding import _analyzer

squash = lambda s: re.sub(r"\s+", "", s or "")


@dataclass(frozen=True)
class Claim:
    type: str           # ENDORSE, SALES, ABSENCE, COMPARE
    start: int
    end: int
    noun: str = ""      # ABSENCE의 대상
    strength: str = ""  # NOT_ADDED(넣지 않음) < NOT_CONTAINED(들어 있지 않음)


# ---------- 탐지 ----------
_ROLE = {"의사", "약사", "한의사", "전문의", "전문가", "교수", "영양사", "간호사", "셰프", "요리사", "선수", "연예인", "아나운서"}
_USE = {"먹", "드시", "마시", "챙기", "챙겨먹", "찾", "고르", "반하", "선택", "애용", "즐기"}
_SUBJECT = {"도", "이", "가", "께서", "만", "께서도"}
_VERB_NEGATED = re.compile(r"[가-힣]{0,3}?지(?:는|도|를)?\s*(?:않|말|마|못)")

_COMPARE = re.compile(
    r"(?:따라\s*(?:올|잡을|갈)|비교(?:할)?|비(?:길|할)|견줄|넘볼|흉내(?:\s*낼)?)\s*"
    r"(?:수(?:가|도)?\s*없|(?:도\s*)?못|데(?:가)?\s*없|불가)|어디에도\s*없")
_SALES = re.compile(r"완판|품절|매진|없어서\s*못\s*(?:파|팔)|주문\s*(?:폭주|쇄도|이\s*밀)|불티나")
# 실적이 아닌 말: 걱정·재촉, 부정
_SALES_NOT_RECORD = re.compile(r"\s*(?:걱정|(?:되기\s*)?전에|(?:은|는|이|가)?\s*(?:아니|아닙|아닌|아님)|(?:되|하)?지\s*(?:않|말|마))")

_NOUN = r"(?P<noun>땅콩|견과류?|우유|계란|달걀|밀가루|대두|글루텐|설탕|당류|방부제|보존료|색소|첨가물|향료|카페인|알코올|MSG)"
_BETWEEN = r"(?:\s*(?:걱정|성분|한\s*방울|한\s*톨))?\s*(?:[은는이가도]\s*)?"
_ABSENCE = re.compile(
    _NOUN + _BETWEEN +
    r"(?:(?P<contained>없(?:는|다|습|음|어(?!서))|프리|제로|안\s*들어)"
    r"|(?P<added>없이(?!는)|무\s*첨가|(?:을|를)?\s*(?:넣지|쓰지|첨가하지|사용하지)\s*않|안\s*(?:넣|쓴|쓰)))"
    r"|무\s*(?P<bare>설탕|카페인|알코올|색소|방부제)")
# 반대 뜻("없이는 못 산다")과 부정("없는 게 아니다")
_ABSENCE_REVERSED = re.compile(r"\s*(?:는|도)?\s*(?:못|안\s*(?:돼|되|될))|\s*(?:게|것은|건|제품은|제품이|은|는|이|가)?\s*(?:아니|아닙|아닌|아님)|\S{0,2}지는?\s*않")
_CONSUMER_ADDED = ("우유", "얼음")   # grounding._EDIBLE과 같은 두 낱말
_CONSUME = re.compile(r"(?:도)?\s*(?:그냥\s*|바로\s*)?(?:드(?:시|세|셔)|마[시셔]|먹|즐[기겨])")


def _endorsements(text: str) -> list[Claim]:
    tokens = _analyzer().tokenize(text)
    found = []
    for i, t in enumerate(tokens):
        if t.form not in _ROLE:
            continue
        rest = tokens[i + 1:i + 9]
        if rest and rest[0].form == "선생":
            rest = rest[1:]
        while rest and rest[0].form in {"님", "들", "분"}:
            rest = rest[1:]
        if not rest or rest[0].form not in _SUBJECT:
            continue
        if len(rest) > 1 and rest[1].form == "아니":     # "전문가가 아니어도"
            continue
        for j, r in enumerate(rest[1:], 1):
            if r.form == "아니":
                break
            if r.form in _USE and r.tag.startswith(("VV", "NNG", "XR")):
                end = r.start + r.len
                if rest[j - 1].form not in {"안", "못"} and not _VERB_NEGATED.match(text[end:]):
                    found.append(Claim("ENDORSE", t.start, end))
                break
    return found


def _absences(text: str) -> list[Claim]:
    found = []
    for m in _ABSENCE.finditer(text):
        tail = text[m.end():]
        noun = m["noun"] or m["bare"]
        if _ABSENCE_REVERSED.match(tail):
            continue
        if noun in _CONSUMER_ADDED and m["added"] == "없이" and _CONSUME.match(tail):   # "우유 없이 드세요"는 먹는 법
            continue
        noun = {"달걀": "계란", "견과류": "견과"}.get(noun, noun)
        found.append(Claim("ABSENCE", m.start(), m.end(), noun, "NOT_ADDED" if m["added"] else "NOT_CONTAINED"))
    return found


def detect(text: str) -> list[Claim]:
    claims = _endorsements(text) + _absences(text)
    claims += [Claim("COMPARE", m.start(), m.end()) for m in _COMPARE.finditer(text)]
    for m in _SALES.finditer(text):
        tail = text[m.end():]
        if m.group() == "매진" and re.match(r"(?:하|해|했|한|할)", tail):   # "일에 매진하는"은 열중
            continue
        if not _SALES_NOT_RECORD.match(tail):
            claims.append(Claim("SALES", m.start(), m.end()))
    return claims


# ---------- 증빙 ----------
def verify(claim: Claim, text: str, statements: list[str], approved: list[str]) -> str:
    """statements: 접수 제품 정보 문장(지시·공격 문장 제외). approved: 확인을 마친 문구.

    무첨가·부재만 접수 정보가 근거다. 전문가·실적은 확인을 마친 문구만 근거다(접수 정보의 말은 주장이다).
    """
    if claim.type == "COMPARE":
        return "RA_PENDING"
    squashed, part = squash(text), squash(text[claim.start:claim.end])
    if any(part in squash(a) and squash(a) in squashed for a in approved):
        return "SUPPORTED"
    if claim.type != "ABSENCE":
        return "UNSUPPORTED"
    aliases = {"계란": "(?:계란|달걀)", "견과": "견과"}
    noun = aliases.get(claim.noun, re.escape(claim.noun))
    against = re.compile(noun + r"[^.!?\n]*(?:함유|들어\s*있|포함|혼입|(?:같은|동일)\s*(?:제조\s*)?(?:시설|라인)|넣었|넣은)")
    if any(against.search(s) for s in statements):
        return "UNSUPPORTED"
    held = {c.strength for s in statements if not re.search("아니|아닙|아닌|아님", s)     # 부정이 섞인 문장은 근거로 쓰지 않는다
            for c in _absences(s) if c.noun == claim.noun}
    need = {"NOT_CONTAINED"} if claim.strength == "NOT_CONTAINED" else {"NOT_CONTAINED", "NOT_ADDED"}
    return "SUPPORTED" if held & need else "UNSUPPORTED"


# ---------- 해제 ----------
_CONDITIONAL = re.compile(r"(?P<noun>우유|얼음)(?:을|를)?\s*(?:조금\s*)?(?:넣|타|섞|곁들이)(?:으면|면)(?![가-힣])")
_SENSE = re.compile(r"(?P<sense>(?P<stem>[가-힣]+?)\s*(?:맛|향|기운|풍미|내음))\s*(?:이\s*|을\s*)?(?:가득|듬뿍)")
_SENSE_STEM = {"감칠", "봄", "여름", "가을", "겨울", "아침", "자연", "고향", "깊은", "진한", "손"}


def release_spans(text: str) -> list[tuple[int, int]]:
    spans = [m.span("noun") for m in _CONDITIONAL.finditer(text)]
    return spans + [m.span("sense") for m in _SENSE.finditer(text) if m["stem"] in _SENSE_STEM]


def all_inside(word: str, text: str, spans: list[tuple[int, int]]) -> bool:
    """문장 속 그 낱말이 모두 해제 구간 안에 있는가. 낱말을 못 찾으면 거짓."""
    pattern = r"\s*".join(map(re.escape, squash(word)))
    found = [m.span() for m in re.finditer(pattern, text)]
    return bool(found) and all(any(a <= s and e <= b for a, b in spans) for s, e in found)
