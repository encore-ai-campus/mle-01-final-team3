"""FV-14 원료 이명·한글 수 정상 오차단 개선 (연구 후보, 운영 코드 아님). 검증기 본체는 고치지 않는다.

막힌 문장을 표준 표기(제품 주원료의 대표명, 아라비아 숫자)로 바꿔 다시 검사하되, 아래를 모두 만족할 때만 푼다.
  1. 막은 사유가 원료 이름 계열(NEW_INGREDIENT, UNGROUNDED_TERM)뿐이고 보안 차단이 아니다
  2. 바꾼 문장이 '원료·수량·포장을 적은 단순 구성 문장'이다 (다른 말이 하나라도 있으면 풀지 않는다)
  3. 원료 사용 부위가 충돌·정보 부족·조회 불가인 문장이 아니다
  4. 바꾼 문장이 같은 검사를 모두 통과한다
"""
import json
import re
from functools import lru_cache
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[3] / "data/data_parsing/02_일반식품/원본 데이터/식품원료/food_raw_material.jsonl"
INGREDIENT_CODES = {"NEW_INGREDIENT", "UNGROUNDED_TERM"}
# 사전에 없는 표기. 담당자 승인 전에는 운영 사전이 아니다. (근거: 아몬드의 사전 영문명 'Sweet almond')
EXTRA = {"아몬드": ("Almond",)}
WHOLE = "통"    # 주원료 앞에 붙는 '통째' 수식어
_BOUND = r"(?=$|\s|[.,!]|을|를|이|가|은|는|의|에|로|으로|와|과)"
_UNIT = r"(?:mg|kg|g|mL|ml|L|밀리그램|그램|밀리리터|%|퍼센트)"
_PACK = r"(?:정|포|환|캡슐|알|스틱|티백|병|봉지|봉|팩|캔|개입|개|박스|상자|차|한|두|세)"
_PREDICATE = r"(?:담았습니다|담았어요|담았다|담은|담긴|넣었습니다|넣은|함유한|함유|들어간)"
_PARTICLE = r"(?:으로|을|를|이|가|은|는|의|에|로|와|과)"
squash = lambda s: re.sub(r"\s+", "", s or "")
loose = lambda s: r"\s*".join(map(re.escape, squash(s)))     # "비타민 C" = "비타민C"


def _bare(name: str) -> str:
    name = squash(re.sub(r"\([^)]*\)|\[[^\]]*\]", "", name))
    while True:
        cut = re.sub(r"(?:동결건조|건조|볶음|발효|농축|추출|분말|가루|엑기스|즙|액|물|뿌리줄기|뿌리|잎|꽃|열매|씨앗|종자|껍질|순|줄기|나무)$", "", name)
        if cut == name or len(cut) < 2:
            return name
        name = cut


@lru_cache(maxsize=1)
def _dictionary():
    """이름 → (학명 묶음, 같은 행의 다른 이름)."""
    species, others = {}, {}
    for line in SOURCE.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        names = {_bare(row["RPRSNT_RAWMTRL_NM"] or "")} | {squash(n) for n in re.split(r"[,;/]", row["RAWMTRL_NCKNM"] or "")}
        names = {n for n in names if re.fullmatch(r"[가-힣]{2,}", n)}
        found = set(re.findall(r"[A-Z][a-z]+ [a-z][a-z\-]+", row["SCNM"] or ""))
        for n in names:
            species.setdefault(n, set()).update(found)
            others.setdefault(n, set()).update(names - {n})
    return species, others


def aliases(ingredient: str) -> set[str]:
    """이 주원료를 가리키는 다른 표기. 다른 종까지 가리키는 이름은 쓰지 않는다."""
    species, others = _dictionary()
    n = squash(ingredient)
    own = species.get(n, set())
    found = {a for a in others.get(n, ()) if own and species.get(a) and species[a] <= own}
    return {a for a in found if not a.endswith("박")} | set(EXTRA.get(n, ()))    # '박'(짜고 남은 것)은 다른 원료다


_UNIT_WORDS = {"밀리그램": "mg", "밀리리터": "ml", "그램": "g"}
_PARTICLES = {"를": "을", "가": "이", "는": "은", "와": "과", "로": "으로"}


def _rename(out: str, alias: str, name: str) -> str:
    """이명을 주원료 이름으로 바꾸고, 받침에 맞게 뒤 조사를 고친다 ("도라지를" → "길경을")."""
    def swap(m):
        jong = (ord(squash(name)[-1]) - 0xAC00) % 28 if "가" <= squash(name)[-1] <= "힣" else 0
        particle = m["p"] or ""
        if jong and not (particle == "로" and jong == 8):
            particle = _PARTICLES.get(particle, particle)
        return name + particle
    return re.sub(rf"(?<![가-힣A-Za-z]){loose(alias)}(?P<p>[를가는와로](?![가-힣]))?{_BOUND}", swap, out, flags=re.I)


def teabag_size(text: str, product: dict) -> str:
    """근거가 '티백 1개 1.2g'인데 문구가 '1.2g 티백'이면, 같은 값임을 확인한 수치를 문구에서 덜어 낸다.
    원료 이름 바로 뒤의 값("둥굴레 1.2g 티백")은 원료 함량일 수 있어 건드리지 않는다."""
    info = " ".join(v for v in (product.get("info") or {}).values() if isinstance(v, str))
    for value, unit in re.findall(r"티백\s*1\s*개\s*(?:당\s*)?(\d+(?:\.\d+)?)\s*(mg|g)(?![A-Za-z])", info):
        m = re.search(rf"(?<![\d.,]){re.escape(value)}\s*{unit}\s+(?=티백)", text)
        names = [squash(n) for n in product.get("ingredients") or []]
        if m and not any(squash(text[:m.start()]).endswith(n) for n in names):
            return text[:m.start()] + text[m.end():]
    return text


def canonical(text: str, product: dict, arabic) -> str:
    """제품 주원료의 이명·'통+원료'를 주원료 이름으로, 한글 수·한글 단위를 숫자·기호로 바꾼다. arabic은 검증기의 기존 변환 함수."""
    out = arabic(text)
    out = re.sub(r"(?<=\d)\s*(밀리그램|밀리리터|그램)", lambda m: _UNIT_WORDS[m[1]], out)
    for ing in product.get("ingredients") or []:
        for alias in sorted(aliases(ing) | {WHOLE + squash(ing)}, key=len, reverse=True):
            out = _rename(out, alias, ing)
    return teabag_size(out, product)


def plain_composition(text: str, product: dict) -> bool:
    names = [*(product.get("ingredients") or []), product.get("title") or "", *(product.get("title") or "").split()]
    pieces = [loose(n) for n in sorted({n for n in names if squash(n)}, key=len, reverse=True)]
    pieces += [r"\d[\d,.]*\s*(?:" + _UNIT + r")?", _UNIT, _PREDICATE, _PACK, _PARTICLE, r"[\s.,!]"]
    return bool(re.fullmatch("(?:" + "|".join(pieces) + ")+", text))


def release(text: str, product: dict, verdict: dict, part_status: list[str], arabic, blocked_again) -> str:
    """풀 수 있으면 바꾼 문장, 아니면 빈 문자열. blocked_again(문장) → 같은 검사에서 막히는가."""
    # 사유가 비어 있으면 수치 확인만 걸린 것이다. 바꾼 문장의 수치 검사가 다시 판단한다
    if verdict["input_security"] or set(verdict["output_codes"]) - INGREDIENT_CODES:
        return ""
    if any(s in ("충돌", "정보 부족", "조회 불가") for s in part_status):
        return ""
    new = canonical(text, product, arabic)
    if new == text or not plain_composition(new, product) or blocked_again(new):
        return ""
    return new
