"""Read confirmed individual-recognition facts from structured source records.

The recognition number identifies an ingredient, not a product. Callers must
only attach the returned facts to a product whose number came from confirmed
product data or an explicitly scoped evaluation fixture.
"""
from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher
import json
from pathlib import Path
import re

from fvsrc.data_extraction.structured_mapper import functional_claim_text
from fvsrc.retrieval.evidence_contract import Evidence


RECORD_DOCS = ("3422fc7d2d8aad23", "389128677e1eb090")
ROOT = Path(__file__).resolve().parents[2]
_NUMBER = re.compile(r"^(?:기능성원료인정)?\s*(?:New)?\s*제?\s*(\d{4})\s*-\s*(\d+)\s*(?:호)?$", re.I)
_SUFFIX = re.compile(r"\([^)]*\d{4}\s*-\s*\d+\s*호?\)", re.I)


def canonical_recognition_no(raw: str | None) -> str | None:
    """Accept only a complete recognition-number spelling and return YYYY-N."""
    match = _NUMBER.fullmatch(str(raw or "").strip())
    return f"{match.group(1)}-{int(match.group(2))}" if match else None


def _ingredient_name(raw: str) -> str:
    return re.sub(r"\s+", "", _SUFFIX.sub("", raw or "")).casefold()


_BRACKETED = re.compile(r"\([^()]*\)|<[^<>]*>|\[[^\[\]]*\]")
_NON_WORD = re.compile(r"[^0-9a-z가-힣]+")


def _name_core(raw: str) -> str:
    """원료명 비교용 핵심 표기: 괄호·꺾쇠 속 보조 표기(영문명·인정번호·상표), 공백·기호를 뗀다."""
    text = (raw or "").casefold()
    while True:
        stripped = _BRACKETED.sub("", text)
        if stripped == text:
            break
        text = stripped
    return _NON_WORD.sub("", text)


def same_ingredient(a: str, b: str) -> bool:
    """같은 인정번호 아래 두 원료명이 같은 원료의 표기 차이인가.

    '루테인 지아잔틴' / '루테인/지아잔틴', '보리 베타글루칸 추출물' / '…(Barley β-glucan Extract)(…호)'처럼
    괄호·기호·띄어쓰기만 다르거나, 한쪽이 다른 쪽을 포함하거나, 글자가 거의 같으면(펩타이드/펩티드) 같다고 본다.
    '차조기등복합추출물' / '크레아틴'처럼 핵심 표기가 다르면 다른 원료다.
    """
    x, y = _name_core(a), _name_core(b)
    if not x or not y:
        return False
    if x == y or (min(len(x), len(y)) >= 3 and (x in y or y in x)):
        return True
    return SequenceMatcher(None, x, y).ratio() >= 0.8


def _has_conflict(names: list[str]) -> bool:
    """이름들이 '같은 원료' 관계로 하나로 이어지지 않으면 충돌이다."""
    names = sorted(set(names))
    groups: list[list[str]] = []
    for name in names:
        joined = [g for g in groups if any(same_ingredient(name, other) for other in g)]
        merged = [name] + [n for g in joined for n in g]
        groups = [g for g in groups if g not in joined] + [merged]
    return len(groups) > 1


class ProductFactSourceMissing(FileNotFoundError):
    """색인할 레코드 파일이나 그 원본 문서가 이 환경에 없다.

    조용히 건너뛰면 '제품 사실 없음'(NO_MATCH)과 '데이터 없음'을 구별할 수 없으므로 실패로 올린다.
    검색 서비스는 이를 PRODUCT_FACT 대상의 FAILED 로 보고한다.
    """


class ProductFactIndex:
    def __init__(self, source_root: Path = ROOT):
        self.source_root = Path(source_root)
        self.by_number: dict[str, list[dict]] = defaultdict(list)
        missing: set[str] = set()
        for document_id in RECORD_DOCS:
            record_path = self.source_root / "data" / "data_chunking" / "records" / f"{document_id}.jsonl"
            if not record_path.is_file():
                missing.add(str(record_path.relative_to(self.source_root)))
                continue
            with record_path.open(encoding="utf-8") as source:
                for line in source:
                    chunk = json.loads(line)
                    fields = json.loads(chunk["text"])
                    number = canonical_recognition_no(fields.get("HF_FNCLTY_MTRAL_RCOGN_NO"))
                    name = fields.get("RAWMTRL_NM") or fields.get("APLC_RAWMTRL_NM") or ""
                    claim = functional_claim_text(fields)
                    source_path = chunk.get("source_path")
                    if not number or not name.strip() or not claim or not source_path:
                        continue
                    if not (self.source_root / source_path).is_file():
                        missing.add(source_path)
                        continue
                    raw_claim = fields.get("PRIMARY_FNCLTY") or fields.get("FNCLTY_CN")
                    quoted = json.dumps(raw_claim, ensure_ascii=False)[1:-1]
                    start = chunk["text"].find(quoted)
                    if start < 0:
                        continue
                    self.by_number[number].append({"chunk": chunk, "name": name, "claim": claim,
                                                   "quote": quoted, "start": start})
        if missing:
            raise ProductFactSourceMissing(
                "개별인정형 제품 사실 원본이 없습니다(데이터를 받은 뒤 다시 실행): " + ", ".join(sorted(missing)))
        self.conflicts = {
            number: [row["chunk"]["chunk_id"] for row in sorted(rows, key=lambda row: row["chunk"]["chunk_id"])]
            for number, rows in self.by_number.items()
            if _has_conflict([row["name"] for row in rows])
        }

    def lookup(self, recognition_no: str | None, *, limit: int | None = None) -> list[Evidence]:
        number = canonical_recognition_no(recognition_no)
        if number is None:
            return []
        records = sorted(self.by_number.get(number, []), key=lambda row: row["chunk"]["chunk_id"])
        # The same official number occasionally names different ingredients in the
        # source files. Such records cannot be attributed to a product automatically.
        if number in self.conflicts:
            return []
        groups: dict[str, list[dict]] = defaultdict(list)
        for row in records:
            groups[re.sub(r"\s+", "", row["claim"])].append(row)
        result = []
        for group in groups.values():
            primary = group[0]
            chunk = primary["chunk"]
            def source_of(row):
                item = row["chunk"]
                return {"url": None, "path": item["source_path"], "page": item.get("source_page"),
                        "span": item.get("source_span") or None}
            result.append(Evidence(
                evidenceType="PRODUCT_FACT", documentId=chunk["document_id"], chunkId=chunk["chunk_id"],
                documentTitle=Path(chunk["source_path"]).stem, documentVersion=None, citation=number,
                quote=primary["quote"], quoteStartOffset=primary["start"],
                quoteEndOffset=primary["start"] + len(primary["quote"]), source=source_of(primary),
                effectiveFrom=None, effectiveTo=None, temporalStatus="UNKNOWN", applicability="CONFIRMED",
                conditions=[f"인정번호 {number}", f"원료명 {primary['name']}"],
                score={"retrieval": 1.0, "rerank": None},
                factText=primary["claim"],
                supportingSources=[{"documentId": row["chunk"]["document_id"],
                                    "chunkId": row["chunk"]["chunk_id"], "source": source_of(row)}
                                   for row in group[1:]],
            ))
        return result[:limit] if limit is not None else result
