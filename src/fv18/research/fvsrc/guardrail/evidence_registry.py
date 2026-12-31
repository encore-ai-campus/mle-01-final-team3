"""근거 원본 기준표 (CP38): 청크 ID 하나에 본문 지문·꼬리표가 하나씩 정해져 있다.

검색 응답의 ID는 이 표를 찾는 단서로만 쓰고, 판정 모델과 보고서에 가는 꼬리표는 여기 값과 git의 문서 목록·시행일 파일에서
다시 만든다. 표(data/agent_contract/evidence_registry.json.gz)는 build_evidence_registry가 운영 청크 파일에서 만든다.
어느 청크 파일로 만들었는지는 data/data_chunking/manifest.json의 지문과 같아야 한다 (tests/test_evidence_registry.py).

청킹 규칙 합의서 13절: 색인 정합성은 날짜를 뺀 본문 지문(corpus_body_sha256)으로 본다. 시행일은 표에 저장한 값을 쓰지 않고
검색기와 같은 현재 파일(청크 파일 + chunk_validity_overrides.csv + document_status.csv)에서 읽는다. 청크 파일 전체 지문은
표를 만든 파일을 적어 두는 이력값이다.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "data" / "agent_contract" / "evidence_registry.json.gz"
UNKNOWN_NOTE = "유효 여부 미확인"
# 인정번호만으로 확인한 사실: 공식 원료의 기능성이며, 접수 제품의 함유·함량·인정 조건 충족은 확인하지 않았다
INGREDIENT_UNCONFIRMED = "INGREDIENT_UNCONFIRMED"


def compact(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def text_hash(text: str) -> str:
    """띄어쓰기·줄바꿈만 다르면 같은 원문으로 본다."""
    return hashlib.sha256(compact(text).encode("utf-8")).hexdigest()[:24]


class Registry:
    def __init__(self, data: dict):
        self.corpus: dict = data.get("corpus") or {}
        self.chunks: dict[str, dict] = data.get("chunks") or {}
        self.titles: dict[str, str] = data.get("titles") or {}  # 문서 목록에 없는 문서의 제목
        self.facts: dict[str, list[dict]] = data.get("facts") or {}
        self.conflicts: frozenset[str] = frozenset(data.get("conflicts") or ())
        self.owners: dict[str, list[str]] = {}
        for chunk_id, row in self.chunks.items():
            self.owners.setdefault(row["h"], []).append(chunk_id)
        self.fact_rows = {fact["chunkId"]: fact for rows in self.facts.values() for fact in rows}

    def owner(self, text: str) -> list[str]:
        """이 본문을 가진 청크 ID들. 다른 청크의 ID를 붙인 근거를 알아보는 데 쓴다."""
        return self.owners.get(text_hash(text), [])

    def index_matches(self, index_version: str | None) -> bool:
        """색인 이름만 있을 때(저장한 검색 응답)의 대조. 이름에는 지문 앞 12자리만 있어 기록용으로만 쓴다.
        워커의 준비 판정은 corpus_problem이 전체 지문으로 한다."""
        # 결합 검색(fused·neo4j_fused)의 이름은 "bm25-<토크나이저>+dense-…"라 뒤의 색인 이름을 본다
        index_version = (index_version or "").rsplit("+", 1)[-1]
        if not index_version.startswith("dense-"):
            return True
        # 예전 file-v0 이름(-noparent-meta-)만 파일 지문이고, body-v1은 본문 지문이다
        key = "textChunksSha256" if "-noparent-meta-" in index_version else "bodySha256"
        return (self.corpus.get(key) or "-")[:12] in index_version

    def corpus_problem(self, manifest: dict | None, chunk_path: Path | None) -> str | None:
        """검색기가 읽은 청크 파일과 고정한 색인의 manifest가 이 표와 같은 본문인지 전체 지문으로 본다. 같으면 None.

        청크 ID·문서 목록·색인 파일 대조는 검색기가 색인을 열 때 이미 한다 (dense_index). 여기서는 그 색인과 청크 파일이
        근거 기준표와 같은 본문인지만 더한다. 날짜·줄바꿈·JSON 키 순서는 본문 지문에 들어가지 않는다.
        """
        body = self.corpus.get("bodySha256") or ""
        if len(body) != 64:
            return "REGISTRY_BODY_HASH_MISSING"
        meta = (manifest or {}).get("corpus")
        if not isinstance(meta, dict) or chunk_path is None:
            return "INDEX_MANIFEST_UNAVAILABLE"
        try:
            actual = body_sha256(chunk_path)
        except (OSError, ValueError):
            return "CHUNK_FILE_UNREADABLE"
        if actual != body:
            return "CHUNK_BODY_MISMATCH"
        # body-v1이 아닌 예전 색인에는 본문 지문이 없다. 검색기가 그 색인을 청크 파일 전체 지문으로 확인했고,
        # 그 파일의 본문은 위에서 대조했다
        if meta.get("identity") == "body-v1" and meta.get("body_sha256") != body:
            return "INDEX_BODY_MISMATCH"
        return None


@lru_cache(maxsize=1)
def load_registry() -> Registry:
    """읽지 못하면 빈 표다. 그때는 확인할 수 없는 근거를 모두 뺀다(판정 조항 원문 기준표만 남는다)."""
    try:
        return Registry(json.loads(gzip.decompress(REGISTRY.read_bytes())))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.error("근거 원본 기준표를 읽지 못했습니다 error_type=%s", type(exc).__name__)
        return Registry({})


@lru_cache(maxsize=4)
def _body_sha256(path: str, mtime_ns: int, size: int) -> str:
    from fvsrc.retrieval.corpus import corpus_body_sha256

    return corpus_body_sha256(Path(path))


def body_sha256(chunk_path: Path) -> str:
    """청크 파일의 본문 지문 (검색기와 같은 함수). 파일이 바뀌지 않았으면 다시 계산하지 않는다."""
    stat = Path(chunk_path).stat()
    return _body_sha256(str(chunk_path), stat.st_mtime_ns, stat.st_size)


_DATE_KEYS_USED = ("effective_from", "effective_to", "validity_verified", "temporal_conflict")


@lru_cache(maxsize=1)
def chunk_dates(chunk_path: Path | None = None) -> dict[str, dict]:
    """검색기가 지금 읽는 청크별 날짜: 청크 파일의 날짜에 날짜 파일을 덧씌운 값 (corpus.load_index_chunks와 같은 규칙).

    검색기처럼 프로세스마다 한 번 읽는다. 청크 파일이 없으면(시험 환경) 날짜 파일만 쓴다. 표에 저장된 날짜는 쓰지 않는다.
    날짜 파일이 깨졌으면 ValueError를 올린다 (심의는 검색 실패로 끝난다).
    """
    from fvsrc.data_chunking import chunk_store
    from fvsrc.retrieval import chunk_validity

    path = Path(chunk_path or chunk_store.TEXT_PATH)
    dates_path = chunk_validity.dates_path_for(path)
    overrides = chunk_validity.load(dates_path) if dates_path else {}
    if not path.is_file():
        return {chunk_id: chunk_validity.chunk_fields(row) for chunk_id, row in overrides.items()}
    dated = {}
    for chunk in chunk_store.iter_chunks(source=path):
        if chunk["chunk_id"] in overrides or any(key in chunk for key in _DATE_KEYS_USED):
            merged = chunk_validity.merge_dates(chunk, overrides)
            if own := {key: merged[key] for key in _DATE_KEYS_USED if key in merged}:
                dated[chunk["chunk_id"]] = own
    return dated


@lru_cache(maxsize=1)
def _documents() -> tuple[dict, dict]:
    """git에 있는 (문서 목록, 문서 시행 상태) 표. 검색기가 읽는 파일과 같다."""
    from fvsrc.retrieval.document_status import load_temporal_metadata

    with (ROOT / "data" / "document_registry.csv").open(encoding="utf-8-sig", newline="") as fh:
        listed = {row["document_id"]: row for row in csv.DictReader(fh)}
    return listed, load_temporal_metadata()


def title_and_version(registry: Registry, document_id: str) -> tuple[str | None, str | None]:
    row = _documents()[0].get(document_id, {})
    return row.get("title") or registry.titles.get(document_id), row.get("version") or None


def period(registry: Registry, chunk_id: str, as_of: str) -> tuple[str, str | None, str | None] | None:
    """(시행 상태, 시작일, 종료일). 검색기(bm25_retriever.make_hit)와 같은 순서로 다시 구한다. 표에 없는 청크면 None."""
    from fvsrc.retrieval.document_status import temporal_status

    row = registry.chunks.get(chunk_id)
    if row is None:
        return None
    _, documents = _documents()
    metadata = documents.get(row["d"], {})
    own = chunk_dates().get(chunk_id, {})
    if any(key in own for key in ("effective_from", "effective_to", "temporal_conflict")):
        metadata = {**metadata, **own}
    return (temporal_status(metadata, as_of), metadata.get("effective_from") or None,
            metadata.get("effective_to") or None)


class ChunkView:
    """build_hierarchy가 읽는 청크 모양. 본문은 쓰지 않아 자리만 채운다."""

    def __init__(self, registry: Registry):
        self.rows = registry.chunks

    def __getitem__(self, chunk_id: str) -> dict:
        row = self.rows[chunk_id]
        chunk = {"chunk_id": chunk_id, "document_id": row["d"], "source_path": row["p"], "text": "·",
                 "source_page": row.get("rg", row.get("g")), "source_span": row.get("rs", row.get("s")),
                 **{key: row[key] for key in ("chunk_type", "article", "paragraph", "item", "subitem") if key in row}}
        if "parent" in row:
            chunk["parent_id"] = row["parent"]
        return chunk

    def get(self, chunk_id: str) -> dict | None:
        return self[chunk_id] if chunk_id in self.rows else None


def condition_note(registry: Registry, chunk_id: str, note: str) -> bool:
    """검색기가 붙이는 '딸린 표'·'이어지는 청크' 설명이 표의 관계와 맞는지."""
    row = registry.chunks[chunk_id]
    if found := re.fullmatch(r"본문 (\S+)에 딸린 표", note):
        return row.get("table_role") == "figure" and row.get("parent") == found[1]
    if found := re.fullmatch(r"근거 (\S+)의 문장이 (시작되는 앞|이어지는 다음) 쪽 청크", note):
        origin = registry.chunks.get(found[1], {})
        return origin.get("continued_from" if found[2] == "시작되는 앞" else "continues_to") == chunk_id
    return False


_SEARCH_LABELS = {"bm25": "BM25", "dense": "벡터 검색", "neo4j-vector-cypher": "Neo4j 벡터 검색", "structural": "구조·규칙 조회"}
_CODE = re.compile(r"\d{1,2}(?:-[가-힣])?")
_REFERENCE_LABEL = re.compile(r"인용 조항 →(?: \([0-9제조항호목각의및 ㆍ·,~\-]{1,40}\))?")
_NAME = r"(?: · [0-9A-Za-z가-힣 ㆍ·,()/\-]{1,40})?"


def clean_path(registry: Registry, path, target: str):
    """검색 경로(화면에 그대로 보임)의 이름표를 표의 값과 정해진 문구로 다시 만든다. 확인할 수 없으면 None."""
    if path.targetChunkId != target or path.originChunkId not in registry.chunks:
        return None

    def known(value: str | None) -> bool:
        return value is None or value in registry.chunks or bool(_CODE.fullmatch(value))

    steps = []
    for step in path.steps:
        if not (known(step.fromId) and known(step.toId)):
            return None
        update: dict = {}
        if step.kind == "SEARCH":
            names = step.id.split("+")
            if not set(names) <= set(_SEARCH_LABELS):
                return None
            update = {"label": " + ".join(_SEARCH_LABELS[name] for name in names), "code": None, "ruleVersion": None}
        elif step.kind == "CHUNK":
            row = registry.chunks.get(step.id)
            if row is None:
                return None
            title, _ = title_and_version(registry, row["d"])
            update = {"label": f"{title} {row.get('c') or ''}".strip(), "code": None, "ruleVersion": None}
        elif step.kind == "RELATION":
            if step.id == "DEFINED_BY":
                update = {"label": "← 정의 조항" if step.direction == "INCOMING" else "정의 조항 →"}
            elif step.id != "REFERENCES" or not _REFERENCE_LABEL.fullmatch(step.label):
                return None
            update |= {"code": None, "ruleVersion": None}
        else:  # VIOLATION_TYPE
            if (step.code != step.id or not _CODE.fullmatch(step.id)
                    or not re.fullmatch(f"위반 유형 {step.id}{_NAME}", step.label)
                    or not re.fullmatch(r"[0-9A-Za-z가-힣 ._()\-]{0,40}", step.ruleVersion or "")):
                return None
        steps.append(step.model_copy(update=update))
    return path.model_copy(update={"steps": steps})


def declared_ingredients(job) -> list[str]:
    """접수자가 적은 주원료(mainIngredients와 추가 제품 정보의 MAIN_INGREDIENT). 빈 칸은 뺀다."""
    values = [*(job.main_ingredients or []), (job.additional_product_info or {}).get("MAIN_INGREDIENT")]
    return [value.strip() for value in values if value and value.strip()]


def product_facts(registry: Registry, job) -> tuple[list[dict], str | None]:
    """접수 인정번호의 (제품 사실, 상태). 값은 git의 기준표에서만 읽고 검색 응답의 값은 쓰지 않는다.

    인정번호(recognitionNo)가 조회 키다. 번호가 가리키는 원료가 하나이고 충돌이 없으면 주원료가 비어 있어도 그 원료의
    기능성을 참고 근거로 준다(INGREDIENT_UNCONFIRMED: 제품에 실제로 들어 있는지는 확인하지 않았다).
    주원료를 적었으면 원문 원료명과 같은 사실만 준다. 사실을 주지 않는 이유: NOT_APPLICABLE(건강기능식품이 아니거나
    번호 없음)·CONFLICT(한 번호에 다른 원료)·NO_RECORD(원문에 없는 번호)·INGREDIENT_MISMATCH(다른 원료 입력).
    """
    from fvsrc.retrieval.product_fact_lookup import canonical_recognition_no, same_ingredient

    if job.product_category != "HEALTH_FUNCTIONAL_FOOD" or not job.recognition_no:
        return [], "NOT_APPLICABLE"
    number = canonical_recognition_no(job.recognition_no)
    if number in registry.conflicts:
        return [], "CONFLICT"
    rows = registry.facts.get(number or "", [])
    if not rows:
        return [], "NO_RECORD"
    # 검색기와 같은 개수까지만 (retrieval_evidence.retrieval_request의 topK).
    # 함유를 확인하는 것은 접수한 주원료뿐이다. 추천 중에 적은 주원료(추가 제품 정보)는 확인되지 않은 진술이고 법무 화면에도
    # 보이지 않는다. 접수 주원료가 비어 있을 때 그 값은 어긋남을 알아보는 데만 쓰며, 맞더라도 함유 미확인으로 남는다.
    # 판정·사전 재심의·일반 추천·챗봇 추천이 모두 이 함수를 거친다
    registered = [v.strip() for v in job.main_ingredients or [] if v and v.strip()]
    ingredients = registered or declared_ingredients(job)
    if not ingredients:
        return rows[:5], INGREDIENT_UNCONFIRMED
    matched = [row for row in rows if any(same_ingredient(c.removeprefix("원료명 "), ingredient)
                                          for c in row["conditions"] if c.startswith("원료명 ")
                                          for ingredient in ingredients)]
    if not matched:
        return [], "INGREDIENT_MISMATCH"
    return (matched[:5], None) if registered else (rows[:5], INGREDIENT_UNCONFIRMED)
