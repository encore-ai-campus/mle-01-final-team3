"""표준 원료 매핑(결함 D6): 제품 원재료 한 줄(ProductIngredient)을 원료 마스터(Ingredient)에 잇는다.

스키마 설계서 v1.2: `ProductIngredient -[:REFERS_TO]-> Ingredient` 는 그래프 확장 관계이며 '미확정이면 생성 금지'다.
그래서 아래 규칙으로 **마스터 한 건에만** 맞을 때만 관계를 만들고, 여러 건(애매)·0건(불일치)은 만들지 않고
검토 보고서에만 남긴다.

원료 마스터(전체 레코드에서 색인, 표본에 없던 마스터도 적재 시 함께 만든다)
- 식품원료 목록(food_raw_material): 대표명 RPRSNT_RAWMTRL_NM, 이명 RAWMTRL_NCKNM(쉼표 등으로 구분)
- 건강기능식품 개별인정형 정보·기능성 원료인정현황: 원료명(끝의 '(제2023-5호)' 같은 인정번호 표기 제거), 인정번호
마스터 개체 ID 는 structured_mapper.extract 결과를 그대로 쓴다 → 추출 파이프라인이 만든 노드와 같은 키로 MERGE.

매칭 규칙(위에서부터, 처음 맞는 규칙에서 멈춤)
1. recognition_no : 원재료명에 '제YYYY-N호' 인정번호 → 그 인정번호의 기능성 원료
2. exact_name     : 공백·대소문자 무시 이름 일치. 대표명(원료명) 일치가 이명 일치보다 우선
3. base_name      : '(고시형)'·함량(%) 표기를 뗀 이름 일치
4. outer_name     : 끝 괄호(예: '비타민B2(리보플라빈)'의 '(리보플라빈)')를 뗀 이름 일치
각 규칙에서 마스터가 2건 이상이면 ambiguous 로 멈춘다(다음 규칙으로 넘어가지 않음).

생성 관계: status=CANDIDATE, verification_status=RULE_MATCHED, mapping_status=<규칙>(사람 검수 전).
근거: Evidence(ev:refers:…) — 제품 원재료 청크와 원료 마스터 청크를 둘 다 CITES.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from src.data_extraction import normalization as N
from src.data_extraction import structured_mapper as SM

RAW_MATERIAL_DOC = "3e85ebc3edc60881"                         # 식품원료 목록(food_raw_material)
FUNCTIONAL_DOCS = ("3422fc7d2d8aad23", "389128677e1eb090")    # 개별인정형 정보, 기능성 원료인정현황
LOAD_SOURCE = "ingredient_mapping"

_RECOG_RE = re.compile(r"(?:기능성원료인정)?\s*제\s*(\d{4})\s*-\s*(\d+)\s*호")
_RECOG_SUFFIX_RE = re.compile(r"\((?:기능성원료인정)?\s*(?:제\s*)?\d{4}\s*-\s*\d+\s*호?\)\s*$")
_NOTIFIED_RE = re.compile(r"\(\s*고시형\s*\)")
_PCT_RE = re.compile(r"\([^()]*\d\s*%[^()]*\)|[\d.]+\s*%(?:\s*이상|\s*이하)?")   # '(국산 50%)', '30%'
_TRAILING_PAREN_RE = re.compile(r"^(.+?)\s*\([^()]*\)$")
_ALIAS_SPLIT_RE = re.compile(r"[,;/]")


def name_key(name: str | None) -> str:
    """매칭 키: 따옴표·가운뎃점·공백 정리 후 공백 제거, 대소문자 무시."""
    s = N.clean_text(name) or ""
    s = s.replace("ㆍ", "·").replace("・", "·")
    return re.sub(r"\s+", "", s).casefold()


def strip_recognition_suffix(name: str) -> str:
    return _RECOG_SUFFIX_RE.sub("", name or "").strip()


@dataclass
class Master:
    ingredient_id: str
    name: str
    chunk: dict                      # 마스터 노드를 만들 원본 레코드 청크
    kind: str                        # raw_material | functional
    recognition_no: str | None = None


@dataclass
class Match:
    status: str                      # matched | ambiguous | unmatched
    rule: str | None = None
    masters: list[Master] = field(default_factory=list)


class MasterIndex:
    def __init__(self) -> None:
        self.masters: dict[str, Master] = {}
        self.by_name: dict[str, set[str]] = {}       # 대표명·원료명
        self.by_alias: dict[str, set[str]] = {}      # 이명
        self.by_recog: dict[str, str] = {}

    # ---------------------------------------------------------- 색인
    def add_chunk(self, chunk: dict) -> Master | None:
        """마스터 레코드 청크 하나를 색인한다. 개체 ID 는 structured_mapper 결과를 그대로 쓴다."""
        rec = SM.extract(chunk)
        if not rec:
            return None
        ing = next((e for e in rec["entities"] if e["entity_type"] == "Ingredient"), None)
        if ing is None:
            return None
        fields = json.loads(chunk["text"]) if isinstance(chunk.get("text"), str) else {}
        recog = N.normalize_recognition_no(ing.get("official_id")) if ing.get("official_id") else None
        kind = "functional" if chunk["document_id"] in FUNCTIONAL_DOCS else "raw_material"
        master = self.masters.get(ing["entity_id"])
        if master is None:   # 같은 인정번호가 두 자료에 있으면 먼저 본 청크(개별인정형 정보)를 근거로 쓴다
            master = Master(ing["entity_id"], strip_recognition_suffix(ing["mention"]), chunk, kind, recog)
            self.masters[master.ingredient_id] = master
        self._put(self.by_name, master.name, master.ingredient_id)
        if kind == "functional" and fields.get("APLC_RAWMTRL_NM"):
            self._put(self.by_name, strip_recognition_suffix(fields["APLC_RAWMTRL_NM"]), master.ingredient_id)
        for alias in _ALIAS_SPLIT_RE.split(fields.get("RAWMTRL_NCKNM") or ""):
            self._put(self.by_alias, alias, master.ingredient_id)
        if recog:
            self.by_recog.setdefault(recog, master.ingredient_id)
        return master

    @staticmethod
    def _put(table: dict, name: str | None, mid: str) -> None:
        key = name_key(name)
        if key:
            table.setdefault(key, set()).add(mid)

    @classmethod
    def from_chunks(cls, chunks: Iterable[dict]) -> "MasterIndex":
        idx = cls()
        for chunk in chunks:
            idx.add_chunk(chunk)
        return idx

    @classmethod
    def build(cls) -> "MasterIndex":
        from src.data_chunking import chunk_store
        def chunks() -> Iterator[dict]:
            for doc in (*FUNCTIONAL_DOCS, RAW_MATERIAL_DOC):
                yield from chunk_store.iter_chunks(document_id=doc)
        return cls.from_chunks(chunks())

    # ---------------------------------------------------------- 매칭
    def _lookup(self, name: str) -> set[str]:
        key = name_key(name)
        if not key:
            return set()
        return self.by_name.get(key) or self.by_alias.get(key) or set()   # 대표명 일치 우선

    def match(self, raw_name: str, official_id: str | None = None) -> Match:
        """official_id: 원재료 행에 붙은 공식 인정번호(예: '인정:2023-40'). 있으면 이름보다 먼저 본다(D8)."""
        raw = raw_name or ""
        recogs = []
        if official_id:
            recogs.append(N.normalize_recognition_no(official_id))
        m = _RECOG_RE.search(raw)
        if m:
            recogs.append(f"{m.group(1)}-{int(m.group(2))}")
        for recog in recogs:
            mid = self.by_recog.get(recog or "")
            if mid:
                return Match("matched", "recognition_no", [self.masters[mid]])
        candidates = [("exact_name", raw)]
        base = _PCT_RE.sub("", _NOTIFIED_RE.sub("", strip_recognition_suffix(raw))).strip()
        candidates.append(("base_name", base))
        outer = _TRAILING_PAREN_RE.match(base)
        if outer:
            candidates.append(("outer_name", outer.group(1)))
        seen = set()
        for rule, name in candidates:
            key = name_key(name)
            if not key or key in seen:
                continue
            seen.add(key)
            hits = self._lookup(name)
            if len(hits) == 1:
                return Match("matched", rule, [self.masters[next(iter(hits))]])
            if len(hits) > 1:
                return Match("ambiguous", rule, [self.masters[h] for h in sorted(hits)])
        return Match("unmatched")


# -------------------------------------------------------------- 적재 행
def product_ingredients(nodes: Iterable[dict]) -> Iterator[dict]:
    """record_rows 노드 행 중 제품 원재료 한 줄."""
    for n in nodes:
        if n["label"] == "ProductIngredient":
            yield n


def refers_to_rows(pi_node: dict, master: Master, rule: str) -> tuple[list[dict], list[dict]]:
    """REFERS_TO 관계와 그 근거(Evidence → 제품 청크·마스터 청크)."""
    pi_id = pi_node["key"]["ingredient_occurrence_id"]
    raw = pi_node["props"].get("name")
    product_chunk = pi_node["props"].get("source_chunk_id")
    master_chunk = master.chunk["chunk_id"]
    ev_id = f"ev:refers:{pi_id}->{master.ingredient_id}"
    pi_ref = ("ProductIngredient", {"ingredient_occurrence_id": pi_id})
    ing_ref = ("Ingredient", {"ingredient_id": master.ingredient_id})
    ev_ref = ("Evidence", {"evidence_id": ev_id})
    nodes = [{"label": "Evidence", "key": {"evidence_id": ev_id},
              "props": {"predicate": "REFERS_TO", "quote": f"{raw} → {master.name}",
                        "source_chunk_id": product_chunk, "master_chunk_id": master_chunk,
                        "evidence_type": "curated_mapping", "verification_status": "CANDIDATE",
                        "extraction_method": f"ingredient_mapping:{rule}", "load_source": LOAD_SOURCE}}]
    rels = [
        {"type": "REFERS_TO", "from": pi_ref, "to": ing_ref,
         "props": {"mapping_status": rule, "status": "CANDIDATE", "verification_status": "RULE_MATCHED",
                   "review_status": "not_reviewed", "raw_name": raw, "master_name": master.name,
                   "master_kind": master.kind, "source_chunk_id": product_chunk,
                   "master_chunk_id": master_chunk, "evidence_id": ev_id, "load_source": LOAD_SOURCE}},
        {"type": "ASSERTS", "from": pi_ref, "to": ev_ref,
         "props": {"evidence_id": ev_id, "predicate": "REFERS_TO", "load_source": LOAD_SOURCE}},
        {"type": "OBJECT", "from": ev_ref, "to": ing_ref, "props": {"load_source": LOAD_SOURCE}},
    ]
    for cid in dict.fromkeys(c for c in (product_chunk, master_chunk) if c):
        rels.append({"type": "CITES", "from": ev_ref, "to": ("Chunk", {"chunk_id": cid}),
                     "props": {"source_chunk_id": cid, "load_source": LOAD_SOURCE}})
    return nodes, rels


def report_row(pi_node: dict, match: Match) -> dict:
    return {"ingredient_occurrence_id": pi_node["key"]["ingredient_occurrence_id"],
            "raw_name": pi_node["props"].get("name"), "ingredient_role": pi_node["props"].get("ingredient_role"),
            "product_chunk_id": pi_node["props"].get("source_chunk_id"),
            "status": match.status, "rule": match.rule,
            "masters": [{"ingredient_id": m.ingredient_id, "name": m.name, "kind": m.kind,
                         "chunk_id": m.chunk["chunk_id"]} for m in match.masters[:10]],
            "review": "미검수"}


def summarize(rows: Iterable[dict]) -> dict:
    status, rule = Counter(), Counter()
    for r in rows:
        status[r["status"]] += 1
        if r["status"] == "matched":
            rule[r["rule"]] += 1
    total = sum(status.values())
    return {"product_ingredients": total, "by_status": dict(status), "matched_by_rule": dict(rule),
            "matched_rate": round(status["matched"] / total, 4) if total else None}


def write_report(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
