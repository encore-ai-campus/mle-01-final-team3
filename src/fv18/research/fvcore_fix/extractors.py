"""추출기 A~E. 모두 extract(text, case=, candidates=, source=) -> Extraction. 검증 규칙은 갖지 않는다.

A RuleExtractor     기존 Kiwi·Decimal·사전 (FV-06의 변환과 같은 뜻, 새 규칙 없음)
B NuExtractFull     NuExtract 전체 구조화 추출     (모델 호출은 generate 함수로 받는다)
C QwenFull          Qwen 전체 구조화 추출          (위와 같음)
D CandidateLinker   규칙 후보를 고정하고 모델이 대상·역할·기준량만 연결
E GoldExtractor     정답 관계
  StoredExtractor   FV-06에 저장된 추출 결과 재생 (도입 제외된 GLiNER. 안전 장치 점검용)
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import Decimal

from .candidates import Candidate, noun_words, normalize_period
from .schema import ROLES, Extraction, IngredientMention, Relation
from fvsrc.guardrail import suggestion_check as sc

squash = lambda text: re.sub(r"\s+", "", text or "")
_PERIOD_UNITS = ("일", "시간", "분", "개월", "년")


def clean_target(text: str, c: Candidate) -> str:
    """(2) 꾸미는 말·서술어를 원료 대상으로 뽑지 않는다. 대상이 명사류면 그대로, 아니면 끝의 명사류만 남기거나 비운다."""
    head = c.head
    if not head or all(noun_words([head])):
        return head
    words = re.split(r"[.!?\n,]", text[:c.start])[-1].split()
    kept = []
    for word, noun in zip(reversed(words), reversed(noun_words(words))):
        if not noun:
            break
        kept.insert(0, word)
    cleaned = squash("".join(kept))
    return cleaned if cleaned and head.endswith(cleaned) else ""


class RuleExtractor:
    name = "A-rules"

    def extract(self, text, *, case, candidates, source):
        out = []
        for c in candidates:
            if c.marker:
                continue
            sense, counting = c.sense, c.unit in sc._COUNT_UNITS
            if c.context_role and c.context_role != "ratio":
                role = c.context_role
            elif sense.role == "intake":
                role = "per_dose"
            elif counting:
                role = "count"
            elif c.unit == "%":
                role = "ratio"
            elif c.unit in ("mass", "volume"):
                role = "amount" if c.head else "size"
            elif c.unit in _PERIOD_UNITS:
                role = "period"
            else:
                role = "size"
            out.append(Relation(c.value, c.unit, role, target=clean_target(text, c), basis=c.basis, bound=c.bound,
                                value_high=c.value_high, start=c.start, end=c.end, surface=c.surface, origin="rule"))
        return Extraction(relations=out, ingredients=[IngredientMention(n) for n in sc.contained_names(sc._normalize(text))])


def _from_common(item: dict, origin: str) -> Relation:
    """FV-06 형식 {value, unit, role, target, basis(낱말), bound} → 공통 구조. 위치는 없다."""
    value, unit = normalize_period(item["value"], item["unit"])
    return Relation(value, unit, item["role"], target=squash(item["target"]),
                    basis=f"unit:{item['basis']}" if item["basis"] else "", bound=item["bound"], origin=origin)


class GoldExtractor:
    name = "E-gold"

    def extract(self, text, *, case, candidates, source):
        gold = case["gold"]
        if source == "claim":
            entry = {"quantities": gold["claim"], "ingredients": gold["claim_ingredients"]}
        else:
            entry = gold["evidence"][source.split(":")[1]]
        return Extraction(relations=[_from_common(q, "gold") for q in entry["quantities"]],
                          ingredients=[IngredientMention(n) for n in entry["ingredients"]])


class StoredExtractor:
    """FV-06 저장 결과. 근거는 정보 값 단위로 저장돼 있어 그 값 전체의 관계를 돌려준다."""

    def __init__(self, label: str, prediction: dict):
        self.name, self.prediction = f"stored-{label}", prediction

    def extract(self, text, *, case, candidates, source):
        if source == "claim":
            entry = self.prediction["claims"][case["uid"]]
        else:
            value = case["product"]["info"][source.split(":")[1]]
            entry = self.prediction["evidence"][f"{case['product']['title']}\t{value}"]
        return Extraction(relations=[_from_common(q, "model") for q in entry["quantities"]],
                          ingredients=[IngredientMention(n) for n in entry["ingredients"]])


# ---------- 모델 추출기 (B·C·D). 이 단계에서는 가짜 generate로만 시험한다 ----------

ROLE_KO = {"낱개 크기": "size", "성분 함량": "amount", "함량 비율": "ratio", "포장 개수": "count", "총량": "total",
           "1회량": "per_dose", "하루 횟수": "freq", "하루량": "daily", "최대 허용량": "max_limit", "제조 기간": "process",
           "판매 기간": "sales_period", "효과 발생 기간": "effect_period", "일상 기간": "ordinary", "알 수 없음": "period"}
assert set(ROLE_KO.values()) == set(ROLES)

SYSTEM = ("너는 식품 광고 문장에서 수치 관계를 뽑는다. 문장에 적힌 것만 쓰고 추측하지 않는다. "
          "설명 없이 JSON만 출력한다.")
FULL_PROMPT = """문장의 수치마다 다음을 뽑아라.
text: 문장에 적힌 수치와 단위 그대로
role: {roles} 중 하나
target: 그 수치가 가리키는 원료 이름(문장에 적힌 그대로). 없으면 ""
basis: 무엇 하나당인지 (예: 정, 포, 병, 1회, 1일, 100g). 문장에 없으면 ""
출력: {{"quantities": [{{"text": "", "role": "", "target": "", "basis": ""}}], "ingredients": []}}
문장: {sentence}"""
LINK_PROMPT = """[ ] 안의 수치 하나에 대해 답하라.
role: {roles} 중 하나
target: 그 수치가 가리키는 원료 이름(문장에 적힌 그대로). 없으면 ""
basis: 무엇 하나당인지 (예: 정, 포, 병, 100g). 문장에 없으면 ""
출력: {{"role": "", "target": "", "basis": ""}}
문장: {sentence}"""
NUEXTRACT_TEMPLATE = {"quantities": [{"text": "verbatim-string", "role": list(ROLE_KO), "target": "verbatim-string",
                                      "basis": "verbatim-string"}], "ingredients": ["verbatim-string"]}


def parse_json(answer: str) -> dict:
    """답에서 JSON 객체 하나. 없거나 깨졌으면 ValueError (검증기가 추출 실패로 본다)."""
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S)
    start, end = answer.find("{"), answer.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("JSON 없음")
    return json.loads(answer[start:end + 1])


def parse_basis(word: str) -> str:
    word = squash(word)
    if not word:
        return ""
    if match := re.fullmatch(r"100(g|ml|mL|그램|밀리리터)(?:당|기준)?", word):
        return "per:100000mass" if match[1] in ("g", "그램") else "per:100volume"
    if re.fullmatch(r"(?:1|한)?(?:회|번)(?:당|분)?", word):
        return "dose"
    if re.fullmatch(r"(?:1일|하루)(?:당|분)?", word):
        return "day"
    word = re.sub(r"^(?:1|한)", "", re.sub(r"(?:당|마다|에)$", "", word))
    return f"unit:{word}"


def parse_quantity(surface: str) -> tuple[str, str]:
    """"100mg" → ("100", "mass"). 환산은 규칙 후보와 같다. 읽지 못하면 ValueError."""
    match = sc.QUANTITY_RE.search(sc.digitize(sc._normalize(surface)))
    if not match or not match[3]:
        raise ValueError(f"수치를 읽지 못함: {surface}")
    number, scale, unit = match.groups()
    value = Decimal(number.replace(",", "")) * sc._SCALE.get(scale, 1)
    unit = sc._UNIT_NAMES.get(unit.lower(), unit.lower())
    for kind, table in (("mass", sc._MASS), ("volume", sc._VOLUME)):
        if unit in table:
            value, unit = value * table[unit], kind
            break
    return normalize_period(str(value), unit)


class FullExtractor:
    """전체 구조화 추출. generate(system, user) -> str."""

    def __init__(self, name: str, generate: Callable[[str, str], str]):
        self.name, self.generate = name, generate

    def prompt(self, sentence: str) -> str:
        return FULL_PROMPT.format(roles=" / ".join(ROLE_KO), sentence=sentence)

    def extract(self, text, *, case, candidates, source):
        data = parse_json(self.generate(SYSTEM, self.prompt(text)))
        relations, cursor = [], {}
        for item in data["quantities"]:
            surface = str(item.get("text") or "")
            try:
                value, unit = parse_quantity(surface)
            except ValueError:
                continue  # 이 수치는 빠진다. 규칙 후보가 남아 있어 보류가 된다
            start = text.find(surface, cursor.get(surface, 0))
            if start >= 0:
                cursor[surface] = start + len(surface)
            relations.append(Relation(value, unit, ROLE_KO.get(item.get("role"), "period"),
                                      target=squash(str(item.get("target") or "")),
                                      basis=parse_basis(str(item.get("basis") or "")),
                                      start=start if start >= 0 else None, end=start + len(surface) if start >= 0 else None,
                                      surface=surface if start >= 0 else "", origin="model"))
        return Extraction(relations=relations,
                          ingredients=[IngredientMention(str(n)) for n in data.get("ingredients") or []])


class NuExtractFull(FullExtractor):
    """NuExtract는 지시문 대신 틀(template)을 받는다. 문장만 보내고 틀은 생성 쪽에서 붙인다."""

    def __init__(self, generate, name: str = "B-nuextract"):
        super().__init__(name, generate)

    def prompt(self, sentence: str) -> str:
        return sentence


class QwenFull(FullExtractor):
    def __init__(self, generate, name: str = "C-qwen"):
        super().__init__(name, generate)


class CandidateLinker:
    """규칙 후보마다 [ ]로 표시해 대상·역할·기준만 묻는다. 값·단위·위치는 바꿀 수 없다."""

    def __init__(self, generate, name: str = "D-linker"):
        self.name, self.generate = name, generate

    def extract(self, text, *, case, candidates, source):
        relations = []
        for c in candidates:
            if c.marker:
                continue
            marked = f"{text[:c.start]}[{text[c.start:c.end]}]{text[c.end:]}"
            try:
                data = parse_json(self.generate(SYSTEM, LINK_PROMPT.format(roles=" / ".join(ROLE_KO), sentence=marked)))
                role = ROLE_KO[data["role"]]
            except (ValueError, KeyError, TypeError):
                continue  # 이 후보만 연결 실패
            relations.append(Relation(c.value, c.unit, role, target=squash(str(data.get("target") or "")),
                                      basis=parse_basis(str(data.get("basis") or "")), bound=c.bound,
                                      value_high=c.value_high, start=c.start, end=c.end, surface=c.surface, origin="model"))
        return Extraction(relations=relations)
