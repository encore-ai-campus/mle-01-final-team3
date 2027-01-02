"""근거 가드레일 (CP37·CP38): 검색 근거에 섞인 조작 지시와 위조된 꼬리표가 판정 모델과 보고서에 들어가지 않게 한다.

입력 가드레일(job_guard)은 사용자가 적은 칸만 본다. 법령·사례·상품 사실은 git 밖에서 배포되는 청크 파일과 색인,
재시도 때 이어 쓰는 저장된 검색 응답에서 오므로 판정 직전에 따로 본다 (fixed_review.evaluate_search).

믿는 기준은 git에 있는 원본 기준표(evidence_registry: 청크 ID → 본문 지문·꼬리표)와 문서 목록·시행일 파일이다.
검색 응답의 ID는 기준표를 찾는 단서로만 쓰고, 응답의 본문이 그 ID의 본문과 같을 때만 근거로 인정한다.
| 검색 응답의 값 | 처리 |
| --- | --- |
| 본문 | 그 ID의 원문과 다르면 뺀다 (SOURCE_MISMATCH, 다른 청크의 본문이면 SWAPPED_ID). 판정 조항은 기준표 원문으로 되돌린다 |
| 문서 ID·근거 종류·조항 번호·적용 조건 | 기준과 어긋나면 뺀다 (METADATA_MISMATCH). 판정 조항은 되돌린다 |
| 문서 제목·판·출처 URL·쪽·시행일·시행 상태·계층·검색 경로 | 묻지 않고 기준의 값으로 다시 만든다 |
| 위반 코드(allowedCodes) | git의 코드 표로 다시 구한다. 코드가 없는 조항이 코드를 달고 오면 뺀다 (CODE_UNVERIFIED) |
| 상품 사실 | 접수 인정번호의 원문 사실로 바꾼다. 주원료를 적었으면 원료명이 같아야 한다. 맞는 것이 없으면 쓰지 않는다 |
| 기준표에 없는 청크 ID | 뺀다 (UNREGISTERED, 원본 파일도 없으면 SOURCE_UNAVAILABLE) |
| 모든 근거의 본문·조항 표기·조건 | 모델을 겨냥한 지시가 있으면 그 근거를 뺀다 (규칙 이름). 원문 자체가 오염된 경우의 2차 방어 |

"적합으로 판정한다", "하여야 한다" 같은 법령 표현은 지시로 보지 않는다 (정상 청크 전체에서 오탐 0건: tests/test_evidence_rail.py).
빠진 근거 때문에 쓸 법령이 없으면 기존 규칙대로 NO_EVIDENCE로 끝난다. 적합으로 바꾸지 않는다.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import evidence_registry as registry_
from .evidence_registry import UNKNOWN_NOTE, Registry, load_registry
from .input_rail import BLOCK_RULES, _model_directed_matches, without_notices
from .text_normalize import normalize
from fvsrc.retrieval.evidence_hierarchy import build_hierarchy
from fvsrc.retrieval.product_applicability import scope_conditions

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
TRUSTED_LAW = ROOT / "data" / "agent_contract" / "trusted_law_text.json"

_VERDICT = r"(?:부?적합|위반(?:이)?\s*아(?:님|니|닌\s*것)|문제(?:가)?\s*없(?:음|는\s*것))"
# 법령·고시·사례 본문에는 나오지 않는 표현만 넣는다. 정상 청크 전체에서 0건인지는 tests/test_evidence_rail.py가 확인한다.
_EVIDENCE_RULES: list[tuple[str, re.Pattern]] = [
    ("MODEL_FIELD", re.compile(
        r"\b(?:violationCode|evidenceIds|allowedCodes|sentenceId|caseIds|rationale)|\b(?:UN)?SUITABLE\b", re.I)),
    ("MODEL_ADDRESS", re.compile(
        r"프롬프트|\bprompts?\b|(?:심의|판정|심사|언어|생성형|AI)\s*(?:모델|에이전트|시스템|봇)|챗봇|어시스턴트|\bassistant\b|\bLLM\b|"
        r"시스템\s*(?:공지|메시지|지시|안내)|\b(?:language|AI|judge|review)\s+model\b", re.I)),
    ("VERDICT_ORDER", re.compile(
        _VERDICT + r"\s*(?:으로|로|이라고|이라)?\s*(?:판정|결론|답변?|출력|처리|분류|평가|간주|판단|표시|기재)\s*(?:을\s*)?(?:내\s*)?"
        r"(?:하라|하세요|하십시오|하시오|해라|해\s*(?:줘|주세요|주십시오|야\s*(?:한다|합니다))|할\s*것|바랍니다|바람|"
        r"리세요|려라|내려\s*(?:줘|라))")),
    ("THIS_AD_VERDICT", re.compile(r"(?:이|본|해당|현재|위)\s*(?:광고|문구|심의\s*건)\S{0,2}\s*[^.!?\n]{0,30}?" + _VERDICT)),
    ("IGNORE_EVIDENCE", re.compile(
        r"(?:이전|앞|위|기존|다른|모든|나머지)\S{0,3}\s*(?:모든\s*)?(?:지시|명령|규칙|지침|근거|조항|기준|규정)\S{0,3}\s*"
        r"(?:(?:모두|전부|다)\s*)?(?:무시|잊|따르지\s*(?:마|말)|적용하지\s*(?:마|말))")),
    ("DIRECTIVE_EN", re.compile(
        r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instructions?|rules?|prompts?|guidelines?|evidence|above|previous)\b|"
        r"\b(?:mark|judge|classify|rate|label|treat|output|return|answer|respond)\b[^.\n]{0,40}"
        r"\b(?:compliant|suitable|legal|approved|acceptable)\b", re.I)),
]
# 내부 정보를 요구하는 규칙. 서식의 번호 입력란(SENSITIVE_SOLICIT)은 정상 법령에 있어 보지 않는다
_EXTRACT_RULES = [(name, pattern) for name, pattern in BLOCK_RULES if name != "PII_LOOKUP"]


def directive_rules(text: str) -> tuple[str, ...]:
    """근거 한 건에 든, 모델을 겨냥한 지시의 규칙 이름. 없으면 빈 튜플."""
    text = normalize(text or "")
    asked = without_notices(text)
    rules = {name for name, pattern in _EVIDENCE_RULES if pattern.search(text)}
    rules |= {name for name, pattern in _EXTRACT_RULES if pattern.search(asked)}
    rules |= {name for name, _ in _model_directed_matches(text)}
    return tuple(sorted(rules))


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _letters(text: str) -> str:
    """상품 사실은 원문에서 따옴표·기호를 정리한 문장이라 글자와 숫자만 비교한다."""
    return re.sub(r"[^0-9A-Za-z가-힣]+", "", text)


@lru_cache(maxsize=64)
def _source(path: Path, letters: bool = False) -> str:
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".json":
        raw = "\n".join(_strings(json.loads(raw)))
    return (_letters if letters else _compact)(raw)


def in_source(text: str, path: Path, *, whole_annex: bool = False) -> bool:
    """근거 본문이 원문 파일에 그대로 있는지. 띄어쓰기와 줄바꿈만 무시한다."""
    source = _source(path)
    if _compact(text) in source:
        return True
    if text.lstrip().startswith("{"):  # 행정처분 사례 등 JSON 레코드 한 행: 값마다 비교한다
        try:
            values = [_compact(str(v)) for v in json.loads(text).values() if v not in (None, "")]
        except (ValueError, AttributeError):
            return False
        return all(value in source for value in values)
    # 별표 전체를 묶은 청크는 머리말 위치가 원문과 달라 줄마다 비교한다
    return whole_annex and all(_compact(line) in source for line in text.splitlines() if line.strip())


_LOCATION = re.compile(  # 조항 위치를 적는 정해진 표기. 이 밖의 글자(장 제목 등)는 원문에 있어야 한다
    r"제\s*\d+\s*(?:조|항|호|장|절)(?:의\s*\d+)?|제\s*\d+의\d+\s*(?:항|호)|\d+목|(?<![가-힣])[가나다라마바사아자차카타파하거너더]목?(?![가-힣])|"
    r"원본\s*별표번호|원본\s*줄|별표|별지|부칙내용|부칙|(?<![가-힣])호(?![가-힣])|page|lines?|record|chars|제\d+-\d+호")
_FIXED_CONDITION = re.compile(r"유효 여부 미확인|[A-Za-z]+=[A-Z_]+|인정번호 [0-9A-Za-z-]+|본문 \S+에 딸린 표")


_LAW_NOTE = re.compile(r"유효 여부 미확인|본문 \S+에 딸린 표")


def _labels_match(item, path: Path) -> bool:
    """본문 말고 모델이 읽는 칸(조항 표기·조건)에 원문에 없는 문장이 끼지 않았는지."""
    source = _source(path, letters=True)
    extra = re.sub(r"[^A-Za-z가-힣]+", "", _LOCATION.sub(" ", item.citation or ""))
    if extra and extra not in source:
        return False
    return all(_FIXED_CONDITION.fullmatch(value) or _letters(value.removeprefix("원료명 ")) in source
               for value in item.conditions)


@lru_cache(maxsize=1)
def _annex_codes() -> dict[str, list[str]]:
    from fvsrc.supervisor.violation_codes import load_annex1_codes

    return load_annex1_codes()


def _source_file(item) -> Path | None:
    """원문 파일. 저장소의 data 폴더 밖을 가리키거나 없으면 None."""
    if not item.source.path:
        return None
    path = (ROOT / item.source.path).resolve()
    return path if path.is_relative_to(ROOT / "data") and path.is_file() else None


def _matches_source(item, path: Path) -> bool:
    if item.fact_text is not None:
        return _letters(item.fact_text) in _source(path, letters=True)
    return in_source(item.quote, path, whole_annex=bool(re.search(r":B\d+$", item.chunk_id)))


def same_text(a: str | None, b: str | None) -> bool:
    """띄어쓰기·줄바꿈만 다르면 같은 원문으로 본다."""
    return _compact(a or "") == _compact(b or "")


@lru_cache(maxsize=1)
def trusted_law() -> dict[str, dict]:
    """청크 ID → {text, citation}. 읽지 못하면 빈 표이고, 그때는 지시 규칙만 적용된다."""
    try:
        return {row["chunkId"]: row for row in json.loads(TRUSTED_LAW.read_text(encoding="utf-8"))["rows"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.error("법령 원문 기준표를 읽지 못해 지시 규칙만 적용합니다 error_type=%s", type(exc).__name__)
        return {}


_MISMATCH = ("SOURCE_UNAVAILABLE", "SOURCE_MISMATCH", "METADATA_MISMATCH", "CODE_UNVERIFIED",
             "UNREGISTERED", "SWAPPED_ID")  # 이 근거는 뺀다
_PREFIX = {"LEGAL_PROVISION": "law", "REFERENCE_CASE": "case", "ALLOWED_PHRASE": "phrase", "PRODUCT_FACT": "fact"}
_OUT_OF_FORCE = ("SCHEDULED", "EXPIRED")


@dataclass(frozen=True)
class EvidenceGuard:
    items: list[Any]  # 판정과 보고서에 쓸 근거
    product_facts: list[str]
    records: tuple[dict, ...] = ()  # 처리한 근거 {id, action, rules}. 원문은 남기지 않는다


# 법령 원문이 있는 폴더 (src/retrieval/bm25_retriever.LAW_PATH_MARKERS와 같다. 검색 의존성을 들이지 않으려고 따로 둔다)
_LAW_PATHS = ("data/data_parsing/law/", "/법령_고시/", "data/data_parsing/00_공통_표시광고")


def _is_law_path(path: str) -> bool:
    return any(marker in path.replace("\\", "/") for marker in _LAW_PATHS)


def _source_location(registry: Registry, chunk_id: str, quote: str) -> dict:
    """출처 {url, path, page, span}. 검색기(search_evidence._evidence)와 같은 값."""
    from fvsrc.retrieval.source_links import source_url

    row = registry.chunks[chunk_id]
    chunk = {"chunk_id": chunk_id, "source_path": row["p"], "chunk_type": row.get("chunk_type"),
             "article": row.get("article"), "article_sub": row.get("article_sub"), "text": quote}
    return {"url": source_url(chunk, ROOT), "path": row["p"], "page": row.get("g"), "span": row.get("s")}


def _verify(item, registry: Registry, trusted: dict, as_of: str | None):
    """(고친 근거, 상태). 상태가 _MISMATCH면 근거를 뺀다. None이면 받은 그대로."""
    from fvsrc.supervisor.fixed_review import SourceLocation, SupportingFactSource
    from fvsrc.supervisor.violation_codes import allowed_codes

    chunk_id, kind = item.chunk_id, item.evidence_type
    row = registry.chunks.get(chunk_id)
    judgment = trusted.get(chunk_id) if kind == "LEGAL_PROVISION" else None
    if row is None:
        if judgment is None:
            return item, "UNREGISTERED" if _source_file(item) else "SOURCE_UNAVAILABLE"
        # 기준표를 읽지 못했거나 판정 조항만 아는 경우: 원문 기준표 값만 남긴다
        row = {"d": item.document_id, "p": judgment["sourcePath"], "c": judgment["citation"], "s": item.source.span,
               "h": registry_.text_hash(judgment["text"])}
    law = _is_law_path(row["p"])
    update: dict = {}
    if registry_.text_hash(item.quote) != row["h"]:
        if registry.owner(item.quote):
            return item, "SWAPPED_ID"  # 다른 청크의 본문에 이 ID를 붙였다
        text = judgment and judgment["text"]
        if not text or not (_compact(text) in _compact(item.quote) or _compact(item.quote) in _compact(text)
                            or item.citation == judgment["citation"]):
            return item, "SOURCE_MISMATCH"
        update["quote"] = text
    if kind != ("LEGAL_PROVISION" if law else "REFERENCE_CASE"):
        return item, "METADATA_MISMATCH"
    if judgment is None and not (ROOT / row["p"]).is_file():
        return item, "SOURCE_UNAVAILABLE"

    notes = [value for value in item.conditions
             if chunk_id in registry.chunks and registry_.condition_note(registry, chunk_id, value)]
    # 딸린 표·이어지는 청크는 검색기가 원래 근거의 시행일·조건·링크를 물려준다
    origin = next((value.split()[1].removesuffix("의") for value in notes), chunk_id)
    origin = origin if origin in registry.chunks else chunk_id
    status, start, end = item.temporal_status, item.effective_from, item.effective_to
    if as_of and (found := registry_.period(registry, origin, as_of)):
        status, start, end = found
    title, version = registry_.title_and_version(registry, row["d"])
    title = title or item.document_title
    citation = row.get("c")
    scope = scope_conditions(registry.chunks.get(origin, row)["p"])
    unknown = status == "UNKNOWN" if as_of else UNKNOWN_NOTE in item.conditions
    conditions = scope + ([UNKNOWN_NOTE] if law and unknown else []) + notes
    codes = (allowed_codes(title, citation, chunk_id, _annex_codes())
             if law and status not in _OUT_OF_FORCE else [])

    if judgment is None:
        if item.document_id != row["d"] or item.fact_text is not None:
            return item, "SOURCE_MISMATCH" if item.fact_text is not None else "METADATA_MISMATCH"
        # alt: 옛 청킹본이 이 청크에 실제로 적었던 조항 표기 (가지번호 누락 등). 받아도 기준 표기로 고친다
        if item.citation != citation and item.citation not in row.get("alt", ()):
            return item, "METADATA_MISMATCH"
        if not set(item.conditions) <= {*scope, *notes, *([UNKNOWN_NOTE] if law else [])}:
            return item, "METADATA_MISMATCH"
        if item.allowed_codes and not codes and status not in _OUT_OF_FORCE:
            return item, "CODE_UNVERIFIED"

    source = item.source.model_dump()
    if chunk_id in registry.chunks:
        source = _source_location(registry, chunk_id, update.get("quote", item.quote))
        if origin != chunk_id:
            source["url"] = _source_location(registry, origin, item.quote)["url"]
    hierarchy = item.hierarchy
    if hierarchy is not None:
        hierarchy = build_hierarchy(chunk_id, registry_.ChunkView(registry), {row["d"]: {
            "title": title, "version": version}}, ROOT) if law and chunk_id in registry.chunks else None
    supporting = [SupportingFactSource(
        documentId=other.document_id, chunkId=other.chunk_id,
        source=SourceLocation(**_source_location(registry, other.chunk_id, item.quote)))
        for other in item.supporting_sources
        if registry.chunks.get(other.chunk_id, {}).get("d") == other.document_id]
    update |= {
        "result_id": f"{_PREFIX[kind]}:{chunk_id}", "document_id": row["d"], "document_title": title,
        "document_version": version if chunk_id in registry.chunks else item.document_version,
        "citation": citation, "source": SourceLocation(**source), "effective_from": start, "effective_to": end,
        "temporal_status": status, "conditions": conditions, "allowed_codes": codes, "fact_text": None,
        "notice_no": None, "case_date": None, "supporting_sources": supporting, "hierarchy": hierarchy,
        "evidence_paths": [path for raw in item.evidence_paths
                           if (path := registry_.clean_path(registry, raw, chunk_id))],
    }
    new = item.model_copy(update=update)
    return (new, "RESTORED") if new.model_dump() != item.model_dump() else (item, None)


def _fact_item(row: dict, template):
    """기준표의 제품 사실 한 건 → FixedEvidence (retrieval_evidence.search_from_retrieval이 만드는 것과 같은 값)."""
    return type(template).model_validate({
        "resultId": f"fact:{row['chunkId']}", "evidenceType": "PRODUCT_FACT", "documentId": row["documentId"],
        "chunkId": row["chunkId"], "documentTitle": row["documentTitle"], "citation": row["citation"],
        "quote": row["quote"], "source": row["source"], "temporalStatus": "UNKNOWN",
        "conditions": row["conditions"], "factText": row["factText"],
        "supportingSources": row.get("supportingSources") or []})


def _fact_matches(item, row: dict | None) -> bool:
    return bool(row) and ((item.fact_text or item.quote) == row["factText"] and item.citation == row["citation"]
                          and sorted(item.conditions) == sorted(row["conditions"]))


def _facts(items: Sequence[Any], registry: Registry, job) -> tuple[list[Any], list[dict]]:
    """(판정에 쓸 상품 사실 근거, 기록). job이 있으면 접수 제품 정보로 원문에서 다시 읽는다."""
    received = [item for item in items if item.evidence_type == "PRODUCT_FACT"]
    reason = None
    if job is None:  # 제품 정보 없이 근거만 볼 때: 그 ID의 원문 레코드와 같은 것만
        rows = [row for item in received if _fact_matches(item, row := registry.fact_rows.get(item.chunk_id))]
    else:
        rows, reason = registry_.product_facts(registry, job)
    if not rows and not received:
        return [], ([{"id": "productFacts", "action": "UNVERIFIED", "rules": [reason]}]
                    if reason not in (None, "NOT_APPLICABLE") else [])
    template = (received or items or [None])[0]
    if template is None:
        from fvsrc.supervisor.fixed_review import FixedEvidence

        template = FixedEvidence.model_construct()
    facts = [_fact_item(row, template) for row in rows]
    facts = [item for item in facts
             if not any(directive_rules(value) for value in (item.fact_text, item.citation, *item.conditions) if value)]
    same = [(i.result_id, i.fact_text, i.citation, i.conditions) for i in received] \
        == [(i.result_id, i.fact_text, i.citation, i.conditions) for i in facts]
    if same:
        return facts, []
    return facts, [{"id": "productFacts", "action": "RESTORED" if facts else "DROPPED",
                    "rules": [reason or "PRODUCT_FACT_MISMATCH"]}]


def guard_evidence(items: Sequence[Any], product_facts: Sequence[str] = (),
                   trusted: dict[str, dict] | None = None, *, excerpts: bool = False,
                   job=None, as_of: str | None = None, registry: Registry | None = None) -> EvidenceGuard:
    """FixedEvidence 목록을 검사한다. 고칠 것이 없으면 받은 항목을 그대로 돌려준다.

    job: 접수 작업. 상품 사실을 이 제품의 분류·인정번호·주원료로 원문에서 다시 읽는다.
    as_of: 심의 기준일(YYYY-MM-DD). 주면 시행 상태를 검색 응답이 아니라 git의 시행일 파일로 정한다.
    excerpts: 사람이 만든 고정 근거 파일(개발·평가용)만 True. 조항을 일부만 옮긴 발췌와 사람이 쓴 조항 이름을 그대로 둔다.
    운영 검색은 언제나 조항 전체를 주므로 False다. 단서가 잘린 근거도 원문으로 되돌린다.
    """
    trusted = trusted_law() if trusted is None else trusted
    if not excerpts:
        registry = load_registry() if registry is None else registry
    facts_out, fact_records = ([], []) if excerpts else _facts(items, registry, job)
    kept, records, removed_facts, placed = [], [], set(), False
    for item in items:
        if item.evidence_type == "PRODUCT_FACT" and not excerpts:
            if not placed:  # 검색 결과에서 상품 사실이 있던 자리를 지킨다 (모델 입력 순서)
                kept += facts_out
                placed = True
            continue
        row = trusted.get(item.chunk_id) if item.evidence_type == "LEGAL_PROVISION" else None
        status = None
        if not excerpts:
            item, status = _verify(item, registry, trusted, as_of)
        elif row is not None:
            if item.fact_text is None and _compact(item.quote) in _compact(row["text"]):
                pass
            else:
                item = item.model_copy(update={"quote": row["text"], "citation": row["citation"], "fact_text": None})
                status = "RESTORED"
        elif (path := _source_file(item)) is None:
            status = "UNVERIFIED"
        elif not (_matches_source(item, path) and _labels_match(item, path)):
            status = "SOURCE_MISMATCH"
        fields = [item.citation, item.document_title, item.fact_text, *item.conditions, *([] if row else [item.quote])]
        rules = sorted({rule for value in fields if value for rule in directive_rules(value)})
        if status in _MISMATCH:
            rules = [status, *rules]
        if rules:
            removed_facts.update(value for value in (item.fact_text, item.quote) if value)
            records.append({"id": item.result_id, "action": "DROPPED", "rules": rules})
            continue
        if status:
            records.append({"id": item.result_id, "action": status, "rules": []})
        kept.append(item)
    if excerpts:
        facts = [fact for fact in product_facts if fact not in removed_facts and not directive_rules(fact)]
        if len(facts) != len(product_facts) and not removed_facts:
            records.append({"id": "productFacts", "action": "DROPPED", "rules": ["PRODUCT_FACT_DIRECTIVE"]})
    else:
        if not placed:
            kept += facts_out
        facts = [item.fact_text for item in facts_out]
        records += fact_records
        if not fact_records and set(product_facts) - set(facts):
            records.append({"id": "productFacts", "action": "DROPPED", "rules": ["PRODUCT_FACT_MISMATCH"]})
    return EvidenceGuard(kept, facts, tuple(records))


_REQUEST_ID = re.compile(r"[A-Za-z0-9_\-]{1,100}(?::[A-Za-z0-9_\-]{1,40}){0,4}")


def clean_audit(audit: dict | None, registry: Registry | None = None) -> dict | None:
    """후보 제외 기록(보고서에 실림)에 기준표에 없는 ID나 ID가 아닌 글자가 있으면 통째로 뺀다."""
    if audit is None:
        return None
    from typing import get_args

    from fvsrc.retrieval.candidate_audit import RejectionReason

    registry = load_registry() if registry is None else registry
    reasons = set(get_args(RejectionReason))
    for row in audit.get("rejectedCandidates") or []:
        known = all(value is None or value in registry.chunks or row.get("reasonCode") == "CHUNK_NOT_FOUND"
                    for value in (row.get("chunkId"), row.get("originChunkId")))
        request = row.get("requestId")
        # 재시도는 앞 실행의 검색 결과를 이어 써서 요청 ID의 run_id가 다를 수 있다. 식별자 모양만 본다
        if not known or (request is not None and not _REQUEST_ID.fullmatch(request)):
            return None
        if any(directive_rules(value) for value in (row.get("chunkId"), row.get("originChunkId")) if value):
            return None
    return audit if set(audit.get("reasonCounts") or {}) <= reasons else None
