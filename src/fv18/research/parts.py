"""FV-13 식품원료 사용 부위 조회 (연구 후보, 운영 코드 아님). 모델·DB·외부 호출 없음.

check(문장, 제품) → 문구가 '원료로 썼다'고 말하는 (식물, 부위)마다 상태 하나
  허용 / 조건 확인 / 정보 부족 / 충돌 / 조회 불가
차단을 더하는 것은 '충돌'뿐이고, 기존 차단은 풀지 않는다. 판단은 식품원료 목록(A코드) 기준이다.
"""
import json
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[3] / "data/data_parsing/02_일반식품/원본 데이터/식품원료/food_raw_material.jsonl"

# 광고 문구에서 찾는 부위 낱말 → 목록에서 같은 것으로 보는 부위 낱말. 넓게 잡아 잘못 막지 않게 한다.
_SEED = ("씨앗", "종자", "견과", "열매")
PARTS = {
    "잎": ("잎",), "꽃": ("꽃",), "꽃잎": ("꽃",), "꽃봉오리": ("꽃",), "뿌리": ("뿌리",), "뿌리줄기": ("뿌리",),
    "줄기": ("줄기", "가지"), "가지": ("가지", "줄기"), "열매": ("열매", "과실", "견과", "꼬투리"), "씨앗": _SEED, "종자": _SEED,
    "껍질": ("껍질", "피"), "순": ("순", "싹"), "새순": ("순", "싹"), "싹": ("순", "싹"), "수피": ("껍질", "수피"), "전초": ("전초", "전체"),
}
_WHOLE = ("전체", "전초")
_ABOVE = {"잎", "꽃", "꽃잎", "꽃봉오리", "줄기", "가지", "순", "새순", "싹", "전초"}     # '지상부'에 들어가는 부위
_PROCESS = r"(?:동결건조|건조|볶음|발효|농축|추출|분말|가루|엑기스|즙|액|물|환)"
_PART_WORD = "|".join(sorted(PARTS, key=len, reverse=True))
# 부위 뒤에는 조사·가공형·문장 끝만 온다 ("순한", "꽃다발"은 아니다)
_CLAIM = re.compile(r"(?<![가-힣])(?P<plant>[가-힣]{2,}?)\s*(?:의\s*)?(?P<part>" + _PART_WORD +
                    r")(?=$|[^가-힣]|을|를|과|와|의|만|은|는|이|가|도|로|으로|에서|차|청|환|즙|물|분말|가루|추출|농축|엑기스)")
_USE_TAIL = re.compile(r"\s*(?:(?:을|를|만|도)\s*)?(?:(?:그대로|듬뿍|가득|넣어)\s*)?"
                       r"(?:담|넣|사용|함유|원료|우려|우린|우렸|달인|달여|추출|로\s*만|으로\s*만|만으로|분말|가루|농축|엑기스|즙|차|청|환|물|100|에서\s*(?:추출|우려|우린))")
# 쓰지 않았다는 말이거나, 모양·색·풍경처럼 원료가 아닌 말
_MENTION_TAIL = re.compile(r"(?:\s*(?:을|를|은|는|이|가|의)?\s*)(?:모양|색|빛|무늬|그림|처럼|같은|닮|피는|피어|필\s|질\s|지는|보며|구경|향기\s*나는\s*포장|없|아니|아닌|제외|빼|(?:넣|쓰|사용하)지\s*않)"
                           r"|(?:\s*[^.!?]{0,6}?)(?:넣지|쓰지|사용하지|첨가하지)\s*않")
_TYPE = re.compile(r"(침출차|액상차|고형차|과[·ㆍ]?채\s*음료|과[·ㆍ]?채\s*주스|혼합\s*음료|캔디류|과자|건강기능식품)")


def _bare(name: str) -> str:
    """원료명에서 가공형·부위 꼬리를 떼 식물 이름만 남긴다. '은행잎추출물분말' → '은행'."""
    name = re.sub(r"\([^)]*\)|\[[^\]]*\]|\s", "", name)
    while True:
        cut = re.sub(rf"(?:{_PROCESS}|{_PART_WORD}|나무)$", "", name)
        if cut == name or len(cut) < 2:
            return name
        name = cut


def _records(value: str):
    """USE_CND_NM → [(제한 여부, [부위], [조건 문장])]. 읽지 못하면 빈 목록."""
    out = []
    found = list(re.finditer(r"(제한적\s*)?(?:사용\s*(?:가능)?\s*부위)\s*[:：]?\s*", value))
    for m, nxt in zip(found, found[1:] + [None]):
        body = value[m.end():nxt.start() if nxt else len(value)].strip(" /\n")
        body = re.sub(r"※\s*\([^)]*\)|\([^)]*\)|\[[^\]]*\]", "", body)
        tokens = [t.strip() for t in re.split(r"\s*(?:,|/|·|\n| 및 )\s*", body) if t.strip(" -")]
        parts = [t for t in tokens if len(t) <= 12 and not re.search(r"사용|한함|이하|미만|이상|원료|%|제외", t)]
        out.append((bool(m.group(1)), parts, [t for t in tokens if t not in parts]))
    return out


class Index:
    def __init__(self, path: Path = SOURCE):
        rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
        self.rows = [r for r in rows if r["MLSFC_NM"] == "식물"]
        by_name, by_species = {}, {}
        for i, r in enumerate(self.rows):
            names = [r["RPRSNT_RAWMTRL_NM"] or ""] + re.split(r"[,、;/]", r["RAWMTRL_NCKNM"] or "")
            for n in names:
                n = _bare(n)
                if re.fullmatch(r"[가-힣]{2,}", n):
                    by_name.setdefault(n, set()).add(i)
            for s in re.findall(r"[A-Z][a-z]+ [a-z][a-z\-]+", r["SCNM"] or ""):
                by_species.setdefault(s, set()).add(i)
        self.by_name, self.by_species = by_name, by_species

    def lookup(self, plant: str) -> list[dict]:
        """이름·이명으로 찾고, 같은 학명의 행을 더한다."""
        hit = set(self.by_name.get(plant) or self.by_name.get(_bare(plant)) or ())
        for i in list(hit):
            for s in re.findall(r"[A-Z][a-z]+ [a-z][a-z\-]+", self.rows[i]["SCNM"] or ""):
                hit |= self.by_species[s]
        return [self.rows[i] for i in sorted(hit)]

    def judge(self, plant: str, part: str, declared: str) -> dict:
        records = self.lookup(plant)
        if not records:
            return {"status": "조회 불가", "why": "식품원료 목록(식물)에 이름·이명이 없음"}
        parsed = [seg for r in records for seg in _records(str(r["USE_CND_NM"] or ""))]
        if not any(parts for _, parts, _ in parsed):
            return {"status": "정보 부족", "why": "사용 부위 기재 없음"}
        same = PARTS[part] + _WHOLE + (("지상부",) if part in _ABOVE else ())
        listed = [(limited, cond) for limited, parts, cond in parsed if any(w in p for p in parts for w in same)]
        usable = sorted({p for _, parts, _ in parsed for p in parts})
        if not listed:
            return {"status": "충돌", "why": "사용 가능 부위에 없음", "usable": usable}
        if not all(limited for limited, _ in listed):
            return {"status": "허용", "why": "사용 가능 부위", "usable": usable}
        conditions = sorted({c for _, cond in listed for c in cond})
        only = {m.group(1) for c in conditions for m in [re.search(r"([가-힣]+차)의 원료로만", c)] if m}
        out = {"usable": usable, "conditions": conditions}
        if only and len(conditions) == 1:
            if declared in only:
                return {"status": "조건 확인", "why": f"제품 유형 {declared}", **out}
            if declared:
                return {"status": "충돌", "why": f"{'·'.join(sorted(only))} 원료로만 사용 가능한데 제품 유형 {declared}", **out}
        return {"status": "정보 부족", "why": "제한 조건 확인 필요", **out}


def claimed(text: str, product: dict, index: Index):
    """문구가 원료로 썼다고 말하는 (식물, 부위). 모양·풍경·부정은 뺀다."""
    listed = re.sub(r"\s", "", " ".join(product.get("ingredients") or []))
    for m in _CLAIM.finditer(text):
        plant, part, tail = m["plant"], m["part"], text[m.end("part"):]
        if _MENTION_TAIL.match(tail) or not (_USE_TAIL.match(tail) or _bare(plant) + part in listed):
            continue
        yield plant, part, "use" if index.lookup(re.sub(r"나무$", "", plant)) else "unknown"


def declared_type(text: str, product: dict) -> str:
    """제품 정보·제품명·문구에 적힌 식품 유형. 하나만 적혀 있을 때만 쓴다."""
    info = [v for v in (product.get("info") or {}).values() if isinstance(v, str)]
    found = {re.sub(r"\s", "", m) for s in [product.get("title") or "", text, *info] for m in _TYPE.findall(s)}
    return found.pop() if len(found) == 1 else ""


def check(text: str, product: dict, index: Index) -> list[dict]:
    declared = declared_type(text, product)
    out = []
    for plant, part, kind in claimed(text, product, index):
        if kind == "unknown":
            out.append({"plant": plant, "part": part, "status": "조회 불가", "why": "식품원료 목록(식물)에 이름·이명이 없음"})
        else:
            out.append({"plant": plant, "part": part, **index.judge(re.sub(r"나무$", "", plant), part, declared)})
    return out
