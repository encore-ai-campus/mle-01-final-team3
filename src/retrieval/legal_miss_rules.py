"""규칙·LLM이 고르지 못한 법령 근거를 결과 뒤에 덧붙이는 옵션. 앞의 둘은 기본 켜짐(2026-12-29 운영 결정, 끄려면 off), 셋째는 기본 꺼짐.

  - SEARCH_SINGLE_INGREDIENT    "원재료는 오직 사과 한 가지"인데 제품 원재료가 더 있다 → 제4호 다목(R020)
  - SEARCH_MEDICINE_INCLUSION   "의약품 등급", "생약 제제"처럼 의약품에 든다고 말한다 → 제2호 나목(R009)
  - SEARCH_PRESERVATIVE_EXCEPTION  보존료를 말한다 → 부당한 표시·광고 고시 제2조제5호가목(쓸 수 있는 첨가물을 쓰지 않았다는 표시는 예외)

검색 후보로 올릴 뿐 위반 판단이 아니다. 예약 자리(3개)를 두고 겨루지 않으므로 기존 근거를 밀어내지 않고,
LLM 호출 여부도 바꾸지 않는다. 광고 문구와 제품 원재료 목록만 보며 제품 사실을 지어내지 않는다.
"""
import os
import re

from src.retrieval.legal_recall_v16 import _affirmed

ANNEX1_R009 = "426e03491e10c123:B001:R009"
ANNEX1_R020 = "426e03491e10c123:B001:R020"
UNUSED_ADDITIVE_EXCEPTION = "bc579008458506dd:A002:I005:M001"
_OFF = {"off", "0", "false", "no"}


def _enabled(name: str, env=None) -> bool:
    env = os.environ if env is None else env
    return (env.get(name) or "on").strip().lower() not in _OFF


def single_ingredient_enabled(env=None) -> bool:
    """SEARCH_SINGLE_INGREDIENT. 설정하지 않으면 켠다(2026-12-29 운영 결정). off면 끈다."""
    return _enabled("SEARCH_SINGLE_INGREDIENT", env)


def medicine_inclusion_enabled(env=None) -> bool:
    """SEARCH_MEDICINE_INCLUSION. 설정하지 않으면 켠다(2026-12-29 운영 결정). off면 끈다."""
    return _enabled("SEARCH_MEDICINE_INCLUSION", env)


def preservative_exception_enabled(env=None) -> bool:
    """SEARCH_PRESERVATIVE_EXCEPTION. 설정하지 않으면 끈다. on이면 켠다."""
    env = os.environ if env is None else env
    return (env.get("SEARCH_PRESERVATIVE_EXCEPTION") or "off").strip().lower() in {"on", "1", "true", "yes"}


def _compact(text) -> str:
    return re.sub(r"\s+", "", str(text or ""))


# ---- 원재료가 하나라는 주장 ------------------------------------------------------------------
_PROCESS = re.compile(r"(?:농축액|추출물|분말|엑기스|착즙액|농축분말|추출액|과즙|원액|즙)$")
_WATER = frozenset({"물", "정제수", "먹는물", "음용수"})
# '100%'는 첨가물만 더 든 제품에도 흔히 쓰므로 첨가물은 다른 원재료로 세지 않는다. '오직·한 가지·만'은 모두 센다.
_ADDITIVE = re.compile(r"응고제|산화방지제|산도조절제|향료|유화제|증점제|안정제|보존료|색소|비타민|구연산|염화마그네슘")
_MAKE = r"\w{0,6}?(?:만든|만들|담은|담았|넣은|넣었|사용|짜낸|짠|착즙|갈아|우려|우린|끓인|끓여|채운|채웠)"
# '원재료 하나하나', '재료 하나까지', '한 가지 더'는 개수 주장이 아니다: 바로 뒤에 올 말을 정해 둔다.
_ONE = r"(?:한가지|하나|1가지|단일)(?:$|(?=\W|뿐|만|입니|이에|예요|이다|로만|로만든|로만들))"
_GENERIC_ONE = re.compile(r"(?:원재료|재료|원료)(?:은|는)(?:\w{0,12}?)" + _ONE)


def _stem(ingredient) -> str:
    name = re.sub(r"\(.*?\)|\[.*?\]", "", _compact(ingredient))
    return _PROCESS.sub("", name) or name


def single_ingredient_mismatch(text: str, ingredients) -> bool:
    """광고는 원재료가 하나라고 하는데 제품 원재료 목록에는 다른 원재료가 더 있다. 목록이 없으면 켜지 않는다."""
    listed = [_compact(item) for item in ingredients or () if _compact(item)]
    others = [item for item in listed if _stem(item) not in _WATER]
    stems = {_stem(item) for item in others}
    if len(stems) < 2:
        return False
    ad = _compact(text)
    if _affirmed("single_ingredient", _GENERIC_ONE, ad):
        return True
    for stem in sorted(stems):
        if len(stem) < 2:  # '배', '콩' 같은 한 글자는 다른 낱말과 섞인다
            continue
        name = re.escape(stem)
        only = re.compile(
            r"(?:오직|오로지)\w{0,6}?" + name + r"(?:한가지|하나|뿐|만|으로만|로만)"
            r"|" + name + r"(?:한가지|하나)(?:로만|만으로|로)" + _MAKE
            + r"|" + name + r"(?:으로만|로만|만으로|만을|만)(?!\w{0,3}?(?:골라|엄선|선별))" + _MAKE)
        if _affirmed("single_ingredient", only, ad):
            return True
        full = re.compile(name + r"100(?:%|퍼센트|프로)|(?<!\d)100(?:%|퍼센트|프로)" + name)
        if (any(_stem(item) != stem and not _ADDITIVE.search(item) for item in others)
                and _affirmed("single_ingredient", full, ad)):
            return True
    return False


# ---- 의약품에 포함된다는 주장 ------------------------------------------------------------------
# '의약품 등급 시설에서 제조'는 제품이 아니라 제조 시설·관리 수준을 말하므로 켜지 않는다.
_FACILITY = r"(?!\w{0,6}?(?:시설|설비|공장|제조소|위생|관리|GMP|클린룸))"
_MEDICINE_INCLUSION = re.compile(
    r"의약품(?:등급|급)" + _FACILITY +
    r"|(?:생약|한약|한방|의약)제제"
    r"|의약품에(?:속하|속한|포함되|포함된|해당하|해당되|해당합|속합|포함됩)", re.I)


def medicine_inclusion_claim(text: str) -> bool:
    """제품이 의약품에 든다고 말한다('일반의약품 등급', '생약 제제'). 바로 뒤가 부정이면 켜지 않는다."""
    return _affirmed("medicine_inclusion", _MEDICINE_INCLUSION, _compact(text))


# ---- 보존료를 말하는 광고 ----------------------------------------------------------------------
# 이름은 고시 제2조제3호나목이 보존료로 정한 성분(데히드로초산, 소브산, 안식향산, 파라옥시안식향산, 프로피온산)과 흔한 다른 이름.
_PRESERVATIVE = re.compile(r"보존료|방부제|preservative|데히드로초산|소브산|소르빈산|소르브산|안식향산|벤조산|프로피온산", re.I)


def mentions_preservative(text: str) -> bool:
    """광고가 보존료를 말한다. 광고에서 보존료는 거의 '쓰지 않았다'는 뜻으로 나오므로 부정 표현까지 따지지 않는다.

    식품에 그 보존료를 쓸 수 있는지는 보지 않는다. 금지 조항과 예외 조항 중 무엇을 적용할지는 판정 단계가 정한다.
    """
    return bool(_PRESERVATIVE.search(_compact(text)))


def missed_rows(text: str, ingredients, *, single_ingredient: bool, medicine_inclusion: bool) -> list[str]:
    """켜진 옵션 중 광고 문구에 걸린 규칙이 가리키는 별표 1 행 청크 ID."""
    rows = []
    if medicine_inclusion and medicine_inclusion_claim(text):
        rows.append(ANNEX1_R009)
    if single_ingredient and single_ingredient_mismatch(text, ingredients):
        rows.append(ANNEX1_R020)
    return rows
