"""BM25 검색기 최소 경로: 텍스트 청크 → Kiwi 토큰 → BM25 → 출처가 붙은 결과.

- 색인 대상: chunk_store.iter_retrieval_chunks() (법령·고시·해설서·사례 텍스트 청크, 레코드 제외)
- 색인 텍스트 = 문맥 머리말(문서 제목·조 제목·source_span) + 청크 본문.
  법령 호·항 청크는 본문이 짧고("3. 건강기능식품이 아닌 것을…") 법령명·조항 번호가 없어서
  "어떤 조항 위반인가" 같은 질의와 연결되지 않는다. 원본 청크는 바꾸지 않고 색인에만 붙인다.
- 토큰: Kiwi 형태소 중 체언·용언 어간·어근·외국어·한자·숫자만 남긴다(조사·어미 제거).
- 토큰 결과는 청크 파일 sha256 + 토크나이저 설정으로 캐시한다(tmp/retrieval/).
"""
from __future__ import annotations

import csv
import hashlib
import pickle
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from rank_bm25 import BM25Okapi

from src.data_chunking import chunk_store as CS

ROOT = CS.ROOT
REGISTRY_PATH = ROOT / "data" / "document_registry.csv"
CACHE_DIR = ROOT / "tmp" / "retrieval"

KEEP_TAG_PREFIXES = ("NN", "VV", "VA", "XR", "SL", "SH", "SN")
TOKENIZER_VERSION = "kiwi-0.23.2:" + ",".join(KEEP_TAG_PREFIXES) + ":ctx-v2-annex-heading:noparent"
SNIPPET_CHARS = 200
MAX_SAVED_CANDIDATES = 8

_ARTICLE_ID = re.compile(r"^(?P<doc>[^:]+):(?P<art>A\d+)")
_ANNEX_ROW_ID = re.compile(r":R(\d+)$")
_ANNEX_ITEM = re.compile(r"^\s*\d+\.\s")
_ANNEX_LETTER = re.compile(r"^\s*[가-하]\.\s")

# 검색 범위. 법령 = 법률·시행령·시행규칙·고시(현행·과거·시행예정 포함) 원문이 있는 폴더.
# 그 밖(해설서·사례집·안내서 등)은 reference.
LAW_PATH_MARKERS = ("data/data_parsing/law/", "/법령_고시/", "data/data_parsing/00_공통_표시광고")
SCOPES = ("all", "law", "reference")


def is_law_chunk(chunk: dict) -> bool:
    path = (chunk.get("source_path") or "").replace("\\", "/")
    return any(m in path for m in LAW_PATH_MARKERS)


def in_scope(chunk: dict, scope: str) -> bool:
    if scope == "all":
        return True
    if scope == "law":
        return is_law_chunk(chunk)
    if scope == "reference":
        return not is_law_chunk(chunk)
    raise ValueError(f"알 수 없는 scope: {scope} (가능: {SCOPES})")


def candidate_indices(chunks, statuses, scope, current_only=False, *, temporal_metadata=None,
                      as_of_date=None, date_policy=None, filters=None) -> list[int]:
    from src.retrieval.document_status import FILTERED_OUT_BY_CURRENT, parse_date, temporal_status
    from src.retrieval.index_exclusions import excluded_ids

    if scope not in SCOPES:
        raise ValueError(f"알 수 없는 scope: {scope}")
    dated = as_of_date is not None or date_policy is not None
    if dated:
        if as_of_date is None or date_policy not in ("IN_FORCE", "FUTURE_PRECHECK"):
            raise ValueError("as_of_date and valid date_policy must be provided together")
        parse_date(as_of_date)
        if current_only:
            raise ValueError("current_only conflicts with date_policy")
        if temporal_metadata is None:
            raise ValueError("date_policy requires temporal metadata")
    if current_only and not statuses:
        raise ValueError("current_only requires document_status metadata")
    if filters is not None and not isinstance(filters, dict):
        raise ValueError("filters must be an object")
    filters = filters or {}
    if set(filters) - {"chunkTypes"}:
        raise ValueError("UNSUPPORTED_FILTER: only chunkTypes is supported")
    types = filters.get("chunkTypes", [])
    if not isinstance(types, list) or any(t not in CS.RETRIEVAL_CHUNK_TYPES for t in types):
        raise ValueError("invalid filters.chunkTypes")
    allowed = {"IN_FORCE", "UNKNOWN"}
    if date_policy == "FUTURE_PRECHECK":
        allowed.add("SCHEDULED")
    dropped_documents = excluded_ids()
    out = []
    for i, c in enumerate(chunks):
        if not in_scope(c, scope) or (types and c.get("chunk_type") not in types):
            continue
        doc_id = c.get("document_id", "")
        if doc_id in dropped_documents:  # 원문이 깨져 근거로 쓸 수 없는 문서
            continue
        if current_only and statuses.get(doc_id) in FILTERED_OUT_BY_CURRENT:
            continue
        if dated and is_law_chunk(c):
            metadata = temporal_metadata.get(doc_id, {})
            # Explicit chunk periods/conflicts override a document-wide period.
            if any(key in c for key in ("effective_from", "effective_to", "temporal_conflict")):
                metadata = {**metadata, **{key: c[key] for key in (
                    "effective_from", "effective_to", "validity_verified", "temporal_conflict") if key in c}}
            if temporal_status(metadata, as_of_date) not in allowed:
                continue
        out.append(i)
    return out


def cached_candidate_indices(saved: dict, chunks, statuses, scope, current_only=False, *, temporal_metadata=None,
                             **kw) -> list[int]:
    """같은 조건의 candidate_indices 결과를 saved에 두고 다시 쓴다. 자료가 바뀌지 않는 검색기 하나가 saved 하나를 쓴다."""
    from src.retrieval.index_exclusions import excluded_ids

    key = (scope, current_only, repr(sorted(kw.items())), excluded_ids())
    found = saved.get(key)
    if found is None:
        found = candidate_indices(chunks, statuses, scope, current_only, temporal_metadata=temporal_metadata, **kw)
        if len(saved) >= MAX_SAVED_CANDIDATES:  # 기준일이 날마다 바뀌어도 쌓이지 않게 비운다
            saved.clear()
        saved[key] = found
    return list(found)  # 받는 쪽이 목록을 고쳐도 저장한 값은 그대로 둔다


def validate_k(k: int) -> None:
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise ValueError("k must be a positive integer")


def make_hit(chunk, rank, score, titles, statuses, temporal_metadata=None, as_of_date=None):
    from src.retrieval.document_status import temporal_status

    text = chunk.get("text") or ""
    metadata = (temporal_metadata or {}).get(chunk.get("document_id", ""), {})
    if any(key in chunk for key in ("effective_from", "effective_to", "temporal_conflict")):
        metadata = {**metadata, **{key: chunk[key] for key in (
            "effective_from", "effective_to", "validity_verified", "temporal_conflict") if key in chunk}}
    return SearchHit(
        rank=rank, score=float(score), chunk_id=chunk["chunk_id"], chunk_type=chunk.get("chunk_type", ""),
        document_title=document_title(chunk, titles), source_span=chunk.get("source_span"),
        source_path=chunk.get("source_path"), source_page=chunk.get("source_page"), text=text,
        snippet=re.sub(r"\s+", " ", text)[:SNIPPET_CHARS],
        doc_status=statuses.get(chunk.get("document_id", "")),
        temporal_status=temporal_status(metadata, as_of_date) if as_of_date is not None else None,
        effective_from=metadata.get("effective_from") or None if as_of_date is not None else None,
        effective_to=metadata.get("effective_to") or None if as_of_date is not None else None)


# ---------------------------------------------------------------- 토큰화
class KiwiTokenizer:
    def __init__(self) -> None:
        from kiwipiepy import Kiwi  # 무거운 import 는 실제로 쓸 때만

        self._kiwi = Kiwi()

    def _keep(self, tokens) -> list[str]:
        return [t.form.lower() for t in tokens if t.tag.startswith(KEEP_TAG_PREFIXES)]

    def __call__(self, text: str) -> list[str]:
        return self._keep(self._kiwi.tokenize(text))

    def batch(self, texts: Iterable[str]) -> list[list[str]]:
        return [self._keep(toks) for toks in self._kiwi.tokenize(texts)]


# ---------------------------------------------------------------- 색인 텍스트
def load_titles(path: Path = REGISTRY_PATH) -> dict[str, str]:
    """document_id → '제목 (판번호)'. 레지스트리가 없으면 빈 dict."""
    if not path.exists():
        return {}
    titles: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            title = (row.get("title") or "").strip()
            version = (row.get("version") or "").strip()
            if title:
                titles[row["document_id"]] = f"{title} ({version})" if version else title
    return titles


def document_title(chunk: dict, titles: dict[str, str]) -> str:
    title = titles.get(chunk.get("document_id", ""))
    if title:
        return title
    return Path(chunk.get("source_path") or "").stem


def article_key(chunk_id: str) -> str | None:
    m = _ARTICLE_ID.match(chunk_id)
    return f"{m['doc']}:{m['art']}" if m else None


def annex_row_headings(chunks: list[dict]) -> dict[str, str]:
    """Map each appendix letter row to its preceding numbered item row."""
    rows = [c for c in chunks if c.get("table_role") == "row" and c.get("parent_id")
            and _ANNEX_ROW_ID.search(c.get("chunk_id", ""))]
    rows.sort(key=lambda c: (c["parent_id"], int(_ANNEX_ROW_ID.search(c["chunk_id"]).group(1))))
    headings: dict[str, str] = {}
    current_parent = current_item = None
    for row in rows:
        if row["parent_id"] != current_parent:
            current_parent, current_item = row["parent_id"], None
        body = (row.get("text") or "").strip()
        if _ANNEX_ITEM.match(body):
            current_item = body
        elif _ANNEX_LETTER.match(body) and current_item:
            headings[row["chunk_id"]] = current_item
    return headings


def context_header(chunk: dict, titles: dict[str, str], article_headings: dict[str, str],
                   annex_headings: dict[str, str] | None = None) -> str:
    parts = [document_title(chunk, titles)]
    key = article_key(chunk["chunk_id"])
    heading = article_headings.get(key) if key else None
    if heading and key != chunk["chunk_id"]:
        parts.append(heading)
    annex_heading = (annex_headings or {}).get(chunk["chunk_id"])
    if annex_heading:
        parts.append(annex_heading)
    # 상위 항목명(원료명·품목 제목, 청킹 규칙 합의서 4절). 본문에 없는 제목을 본문 대신 검색 문맥에만 넣는다.
    # 문서 제목에 이미 있는 이름은 다시 넣지 않는다. heading_path 가 없는 청크는 예전과 같다.
    for heading in chunk.get("heading_path") or ():
        if heading and heading not in (parts[0] or ""):
            parts.append(heading)
    if chunk.get("article") is not None and chunk.get("source_span"):
        parts.append(chunk["source_span"])
    return " | ".join(p for p in parts if p)


def index_text(chunk: dict, titles: dict[str, str], article_headings: dict[str, str],
               annex_headings: dict[str, str] | None = None) -> str:
    return f"{context_header(chunk, titles, article_headings, annex_headings)}\n{chunk.get('text') or ''}"


# ---------------------------------------------------------------- 결과
@dataclass
class SearchHit:
    rank: int
    score: float
    chunk_id: str
    chunk_type: str
    document_title: str
    source_span: str | None
    source_path: str | None
    source_page: int | None
    text: str
    snippet: str = field(default="")
    doc_status: str | None = None
    components: dict | None = None
    temporal_status: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    graph_pairs: tuple[tuple[str, str], ...] = ()
    retrieval_methods: tuple[str, ...] = ()
    observed_paths: tuple[dict, ...] = ()
    graph_pair_details: tuple[tuple[str, str, str | None, str | None], ...] = ()
    score_kind: str = "RETRIEVAL"

    def to_dict(self, *, with_text: bool = False) -> dict:
        d = {
            "rank": self.rank,
            "score": round(self.score, 4),
            "chunk_id": self.chunk_id,
            "chunk_type": self.chunk_type,
            "document_title": self.document_title,
            "source_span": self.source_span,
            "source_page": self.source_page,
            "source_path": self.source_path,
            "doc_status": self.doc_status,
            "snippet": self.snippet,
        }
        if with_text:
            d["text"] = self.text
        for key in ("components", "temporal_status", "effective_from", "effective_to"):
            if getattr(self, key) is not None:
                d[key] = getattr(self, key)
        return d


# ---------------------------------------------------------------- 검색기
class BM25Retriever:
    def __init__(self, chunks: list[dict], tokens: list[list[str]], titles: dict[str, str],
                 tokenizer: KiwiTokenizer, meta: dict | None = None,
                 statuses: dict[str, str] | None = None,
                 temporal_metadata: dict[str, dict] | None = None) -> None:
        if len(chunks) != len(tokens):
            raise ValueError("chunks 와 tokens 길이가 다르다")
        self.chunks = chunks
        self.titles = titles
        self.tokenizer = tokenizer
        self.meta = meta or {}
        self._tokens = tokens
        # 범위별 청크 인덱스(점수는 전체 코퍼스 IDF 로 계산하고, 결과만 범위로 거른다)
        self._scope_idx = {s: [i for i, c in enumerate(chunks) if in_scope(c, s)] for s in SCOPES}
        # document_id → 효력 상태(document_status.csv). current_only 필터에 쓴다
        self.statuses = statuses or {}
        self.temporal_metadata = temporal_metadata
        self._current_idx: dict[str, list[int]] = {}
        self._saved_candidates: dict = {}
        self.bm25 = BM25Okapi(tokens)

    # ---- 생성
    @classmethod
    def from_chunks(cls, chunks: list[dict], *, titles: dict[str, str] | None = None,
                    tokenizer: KiwiTokenizer | None = None, meta: dict | None = None,
                    statuses: dict[str, str] | None = None,
                    temporal_metadata: dict[str, dict] | None = None,
                    article_headings: dict[str, str] | None = None) -> "BM25Retriever":
        titles = titles if titles is not None else {}
        tokenizer = tokenizer or KiwiTokenizer()
        headings = article_headings if article_headings is not None else {
            c["chunk_id"]: c.get("text") or "" for c in chunks if c.get("chunk_type") == "article"}
        annex_headings = annex_row_headings(chunks)
        texts = [index_text(c, titles, headings, annex_headings) for c in chunks]
        return cls(chunks, tokenizer.batch(texts), titles, tokenizer, meta, statuses, temporal_metadata)

    @classmethod
    def from_store(cls, *, chunk_path: Path = CS.TEXT_PATH, use_cache: bool = True,
                   cache_dir: Path = CACHE_DIR) -> "BM25Retriever":
        """text_chunks.jsonl 전체로 색인. 토큰은 (날짜를 뺀 본문 지문, 토크나이저 설정) 기준으로 캐시.

        날짜는 load_index_chunks 가 날짜 파일에서 매번 덧씌우므로 날짜만 바뀌면 캐시를 그대로 쓴다(합의서 13절).
        """
        sha = file_sha256(chunk_path)
        from src.retrieval.corpus import corpus_body_sha256, load_index_chunks
        from src.retrieval import chunk_validity
        body_sha = corpus_body_sha256(chunk_path)
        chunks = load_index_chunks(chunk_path)
        dates_path = chunk_validity.dates_path_for(chunk_path)
        from src.retrieval.document_status import STATUS_PATH, TEMPORAL_FIELDS, load_status, load_temporal_metadata

        titles = load_titles()
        statuses = load_status()
        temporal_metadata = None
        if STATUS_PATH.exists():
            with STATUS_PATH.open(encoding="utf-8-sig", newline="") as fh:
                if set(TEMPORAL_FIELDS).issubset(csv.DictReader(fh).fieldnames or []):
                    temporal_metadata = load_temporal_metadata()
        tokenizer = KiwiTokenizer()
        meta = {"chunk_path": _rel(chunk_path), "chunk_sha256": sha, "body_sha256": body_sha,
                "chunk_dates": {"path": _rel(dates_path), "sha256": chunk_validity.dates_sha256(dates_path)}
                if dates_path else None,
                "chunk_count": len(chunks),
                "tokenizer": TOKENIZER_VERSION, "cache_hit": False,
                "document_status": {"path": _rel(STATUS_PATH), "sha256": file_sha256(STATUS_PATH)}
                if STATUS_PATH.exists() else None}

        registry_sha = file_sha256(REGISTRY_PATH) if REGISTRY_PATH.exists() else ""
        meta["registry_sha256"] = registry_sha
        cache_key = hashlib.sha256((TOKENIZER_VERSION + registry_sha).encode()).hexdigest()[:12]
        cache = cache_dir / f"bm25_tokens_body{body_sha[:16]}_{cache_key}.pkl"
        if use_cache and cache.exists():
            with cache.open("rb") as fh:
                saved = pickle.load(fh)
            if saved.get("chunk_ids") == [c["chunk_id"] for c in chunks]:
                meta["cache_hit"] = True
                return cls(chunks, saved["tokens"], titles, tokenizer, meta, statuses, temporal_metadata)

        retriever = cls.from_chunks(chunks, titles=titles, tokenizer=tokenizer, meta=meta, statuses=statuses, temporal_metadata=temporal_metadata)
        if use_cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with cache.open("wb") as fh:
                pickle.dump({"chunk_ids": [c["chunk_id"] for c in chunks],
                             "tokens": retriever.bm25_tokens}, fh)
        return retriever

    @property
    def bm25_tokens(self) -> list[list[str]]:
        # rank_bm25 는 원 토큰을 보관하지 않으므로 캐시 저장용으로 따로 들고 있다
        return self._tokens

    # ---- 검색
    def _candidates(self, scope: str, current_only: bool, **kw) -> list[int]:
        return cached_candidate_indices(self._saved_candidates, self.chunks, self.statuses, scope, current_only,
                                        temporal_metadata=self.temporal_metadata, **kw)

    def _ranked(self, scores, scope: str, current_only: bool = False, **kw) -> list[int]:
        return sorted(self._candidates(scope, current_only, **kw),
                      key=lambda i: (-scores[i], self.chunks[i]["chunk_id"]))

    def scope_size(self, scope: str, current_only: bool = False, *, as_of_date=None,
                   date_policy=None, filters=None) -> int:
        return len(self._candidates(scope, current_only, as_of_date=as_of_date,
                                   date_policy=date_policy, filters=filters))

    def rank_of(self, query: str, chunk_ids: Iterable[str], scope: str = "all",
                current_only: bool = False, *, as_of_date=None, date_policy=None, filters=None) -> dict:
        self._candidates(scope, current_only, as_of_date=as_of_date, date_policy=date_policy, filters=filters)
        tokens = self.tokenizer(query)
        if not tokens:
            return {cid: None for cid in chunk_ids}
        scores = self.bm25.get_scores(tokens)
        order = self._ranked(scores, scope, current_only, as_of_date=as_of_date,
                             date_policy=date_policy, filters=filters)
        pos = {self.chunks[i]["chunk_id"]: {"rank": n, "score": round(float(scores[i]), 4)}
               for n, i in enumerate(order, start=1)}
        return {cid: pos.get(cid) for cid in chunk_ids}

    def search(self, query: str, k: int = 10, scope: str = "all", current_only: bool = False,
               *, as_of_date=None, date_policy=None, filters=None, allowed_chunk_ids=None) -> list[SearchHit]:
        validate_k(k)
        candidates = self._candidates(scope, current_only, as_of_date=as_of_date,
                                      date_policy=date_policy, filters=filters)
        if allowed_chunk_ids is not None:
            candidates = [i for i in candidates if self.chunks[i]["chunk_id"] in allowed_chunk_ids]
        q_tokens = self.tokenizer(query)
        if not q_tokens:
            return []
        scores = self.bm25.get_scores(q_tokens)
        order = sorted(candidates, key=lambda i: (-scores[i], self.chunks[i]["chunk_id"]))
        order = [i for i in order[:k] if scores[i] > 0]
        return [make_hit(self.chunks[i], rank, scores[i], self.titles, self.statuses,
                         self.temporal_metadata, as_of_date)
                for rank, i in enumerate(order, start=1)]


# ---------------------------------------------------------------- 유틸
def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()
