"""In-process contract adapter with synchronized, reusable model/index caches.

Call initialize_search() once at startup to prewarm, then search_evidence()
for each sentence. No HTTP transport or model loading occurs at import time.
"""
from __future__ import annotations

from collections.abc import Mapping
import csv
from dataclasses import dataclass, field, replace
from functools import partial
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import re
from types import SimpleNamespace
import threading
import time
import traceback

import numpy as np

from pydantic import ValidationError

from src.data_chunking import chunk_store as CS
from src.retrieval.annex_examples import examples_sha256, load_example_meta
from src.retrieval.bm25_retriever import ROOT, TOKENIZER_VERSION, candidate_indices, make_hit
from src.retrieval.dense_index import INDEX_ROOT, INDEX_TEXT_FORMAT, DenseRetriever
from src.retrieval.document_status import REGISTRY_PATH, parse_date
from src.retrieval.evidence_contract import (
    TARGETS, Evidence, Failure, SearchError, SearchRequest, SearchResult, SupportingSource, TargetFailure,
    TargetStatus,
)
from src.retrieval.fusion import FusedRetriever, rrf_fuse
from src.retrieval import continued_chunks, figure_attachments
from src.retrieval.graph_expansion import (
    GraphExpander, GraphLink, graph_expander_from_env, pair_next_to_origin_enabled, place_pairs_after_origins,
)
from src.retrieval.evidence_paths import EvidencePath, PathStep, seed_path, pair_path, reference_path
from src.retrieval.evidence_hierarchy import build_hierarchy
from src.retrieval.evidence_notes import evidence_notes, evidence_notes_enabled
from src.retrieval.candidate_audit import CandidateAuditCollector
from src.retrieval.legal_miss_rules import (
    UNUSED_ADDITIVE_EXCEPTION, medicine_inclusion_enabled, mentions_preservative, missed_rows,
    preservative_exception_enabled, single_ingredient_enabled,
)
from src.retrieval.audit_safety import audit_failure, optional_audit
from src.retrieval.progress import CANDIDATE_KINDS, ProgressReporter
from src.retrieval.source_links import source_url
from src.retrieval.legal_query_expansion import STRATEGY_VERSION, legal_queries
from src.retrieval.legal_candidate_guard import ANNEX1_R012, codes_conflict_with_product, r012_eligible
from src.retrieval.noise_filter import (
    CATEGORY, ORGANIC, SINGLE_LIST, category_mismatch, noise_options, organic_unrelated, single_list,
)
from src.retrieval.legal_recall_v8 import (
    STRATEGY_VERSION as V8_STRATEGY_VERSION, hypothesis_queries,
    narrow_head_ids, narrow_query_heads, preserve_exception,
)
from src.retrieval.legal_recall_v10 import (
    NARROW_RULES as V10_NARROW_RULES, STRATEGY_VERSION as V10_STRATEGY_VERSION, hypothesis_queries_v10,
)
from src.retrieval.legal_nutrient_v13 import STRATEGY_VERSION as V13_STRATEGY_VERSION, nutrient_queries_v13
from src.retrieval.legal_recall_v14 import (
    HFF_TERM_QUERY, NARROW_RULES as V14_NARROW_RULES, STRATEGY_VERSION as V14_STRATEGY_VERSION,
    hff_term_claim, medical_queries_v14,
)
from src.retrieval.legal_recall_v16 import (
    HERBAL_RULE, NARROW_RULES as V16_NARROW_RULES, STRATEGY_VERSION as V16_STRATEGY_VERSION, herbal_match,
    herbal_names, medical_queries_v16,
)
from src.retrieval.legal_llm_fallback import (
    BODY_GATE, NON_HFF, STRATEGY_VERSION as LLM_STRATEGY_VERSION, LlmHypothesizer, TeamHypothesizer, body_change_claim, chunk_for, is_llm_exception, is_llm_rule,
    DIRECT_RULE_CHUNKS, FUNCTIONAL_RULES, disease_context, forced_rule_names, LLM_FUNCTIONAL_RULE, LLM_HEAD_COUNTS, RULE_NAMES, direct_chunk, r012_eligible_llm, llm_fallback_queries, rule_queries,
)
from src.retrieval.legal_recall_v17 import (
    NARROW_RULES as V17_NARROW_RULES, STRATEGY_VERSION as V17_STRATEGY_VERSION, narrow_head_ids_v17,
    RESTAURANT_RULE, attach_exception_rows, herbal_match_v17, narrow_query_heads_v17, queries_v17, r012_eligible_v17,
)
from src.retrieval.legal_reference_v11 import select_cited_item
from src.retrieval.notice_ingredients import build_notice_table, match_notice
from src.retrieval.legal_standard_v12 import (
    STRATEGY_VERSION as V12_STRATEGY_VERSION, nutrient_claim_target, nutrient_exception_target, nutrient_requirements,
    prioritize_scoped_v12,
)
from src.retrieval.legal_selection_v9 import (
    STRATEGY_VERSION as V9_STRATEGY_VERSION, attach_item_heading, item_headings, preserve_exception_keep_top,
    prioritize_scoped,
)
from src.retrieval.product_applicability import (
    RERANK_DEPTH, is_judgment_search_candidate, prioritize, scope_conditions,
)
from src.retrieval.product_fact_lookup import ProductFactIndex, ProductFactSourceMissing
from src.retrieval.vector_backend import backend_name, fetch_manifest
from src.supervisor.violation_codes import allowed_codes, load_annex1_codes

logger = logging.getLogger(__name__)
_SCOPES = {"LEGAL_PROVISION": "law", "REFERENCE_CASE": "reference"}


def _is_legal_information_question(text: str) -> bool:
    """Keep information-seeking questions out of advertising-violation reranking."""
    question = bool(re.search(r"[?？]|무엇|어떻게|어떤|언제|알려\s*주|확인해\s*주", text))
    legal_topic = bool(re.search(r"기준|법령|법률|시행|조항|근거|표시사항|예외|금지", text))
    return question and legal_topic


def _merge_verified_notice_duplicates(items):
    """Merge corresponding, identical chunks from the reviewed duplicate editions."""
    editions = {"5840bab5b8cfa0a8", "459be586daf265c7"}
    out, seen = [], {}
    for item in items:
        if item.documentId not in editions or item.evidenceType != "LEGAL_PROVISION":
            out.append(item)
            continue
        suffix = item.chunkId.partition(":")[2]
        key = (suffix, re.sub(r"\s+", "", item.quote), item.temporalStatus,
               item.effectiveFrom, item.effectiveTo)
        if key not in seen:
            seen[key] = len(out)
            out.append(item)
        else:
            pos = seen[key]
            original = out[pos]
            if original.documentId == item.documentId:
                out.append(item)
                continue
            source = SupportingSource(documentId=item.documentId, chunkId=item.chunkId, source=item.source)
            out[pos] = original.model_copy(update={"supportingSources": [*original.supportingSources, source]})
    return out
HOP_REF_CAP = 3  # hop_items: 찾은 조항 하나가 가리키는 인용 조항을 최대 몇 개까지 붙일지 (3홉, 비OpenAI)


def _hop_scope_list_ids(links, chunks):
    """공통 인용이고 상위 조항이 적용 대상 열거임을 명시한 후보만 제외한다."""
    origins = {}
    for link in links:
        origins.setdefault(link.chunk_id, set()).add(link.origin_chunk_id)
    excluded = set()
    for cid, refs in origins.items():
        if len(refs) < 2 or cid not in chunks:
            continue
        match = re.match(r"^([^:]+:A\d+(?:-\d+)?)", cid)
        if not match:
            continue
        parent = chunks.get(match.group(1))
        if not parent or parent.get("document_id") != chunks[cid].get("document_id"):
            continue
        text = parent.get("text") or ""
        heading = re.match(r"^\s*제\s*\d+\s*조(?:의\s*\d+)?\s*\(([^)]*)\)", text)
        if (heading and "대상" in heading.group(1)
                and re.search(r"다음\s*각\s*호(?:의)?\s*(?:사항|대상)", text)):
            excluded.add(cid)
    return excluded


_FUSED_PREFIX = f"bm25-{TOKENIZER_VERSION}+"
JUDGMENT_SLOTS = 3
LEGAL_STRATEGIES = ("v7.1", "guarded_v8", "guarded_v9", "guarded_v10", "guarded_v11", "guarded_v12", "guarded_v13", "guarded_v14",
                    "guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")
_GUARDED = ("guarded_v8", "guarded_v9", "guarded_v10", "guarded_v11", "guarded_v12", "guarded_v13", "guarded_v14", "guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # 가설 질의·R012 검사·예외 보존을 쓰는 전략
_V9_SELECTION = ("guarded_v9", "guarded_v10", "guarded_v11", "guarded_v12", "guarded_v13", "guarded_v14", "guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # 공전 선택 조정을 쓰는 전략
_V10_QUERIES = ("guarded_v10", "guarded_v11", "guarded_v12", "guarded_v13", "guarded_v14", "guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # 4·7호 가설 질의를 쓰는 전략
_V11_REFERENCES = ("guarded_v11", "guarded_v12", "guarded_v13", "guarded_v14", "guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # 그래프 조항 인용 확장을 쓰는 전략
_V12_NUTRIENTS = ("guarded_v12", "guarded_v13", "guarded_v14", "guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # 공전 영양성분 규칙을 쓰는 전략
_V17 = ("guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # v17 규칙을 쓰는 전략 (_llm은 규칙이 못 잡을 때 LLM 의심 목 질의를 더하는 실험)
_MEANING_RULES = ("guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # v17 뒤에 더한 규칙(legal_llm_fallback.rule_queries 등)을 쓰는 전략
FUNCTIONAL_FIRST = os.getenv("SEARCH_FUNCTIONAL_FIRST", "off").strip().lower() in {"on", "1", "true", "yes"}


def rule_misread_enabled(env=None) -> bool:
    """SEARCH_RULE_MISREAD_FIX. 질병 걱정·원재료 효능 문구 규칙 보완. 설정하지 않으면 켠다(2026-12-24 운영 결정). off면 끈다."""
    env = os.environ if env is None else env
    return (env.get("SEARCH_RULE_MISREAD_FIX") or "on").strip().lower() not in {"off", "0", "false", "no"}


RULE_MISREAD_FIX = rule_misread_enabled()


def ingredient_functional_enabled(env=None) -> bool:
    """SEARCH_INGREDIENT_FUNCTIONAL. 원재료 효능 문구에 제3호(R012) 추가. 설정하지 않으면 켠다(2026-12-24 운영 결정). off면 끈다."""
    env = os.environ if env is None else env
    return (env.get("SEARCH_INGREDIENT_FUNCTIONAL") or "on").strip().lower() not in {"off", "0", "false", "no"}


INGREDIENT_FUNCTIONAL = ingredient_functional_enabled()
# 기본 켜짐: 조각만 봐서는 금지인지 예외인지 모르는 법령 근거에 설명을 붙인다 (src/retrieval/evidence_notes.py)
EVIDENCE_NOTES = evidence_notes_enabled()
# 기본 켜짐: 원재료 개수 불일치 → 4-다(R020), 의약품에 든다는 표현 → 2-나(R009) (src/retrieval/legal_miss_rules.py)
SINGLE_INGREDIENT = single_ingredient_enabled()
MEDICINE_INCLUSION = medicine_inclusion_enabled()
# 기본 꺼짐: 보존료를 말하는 광고에 고시 제2조제5호가목(쓰지 않은 첨가물 표시의 예외)을 덧붙인다 (같은 파일)
PRESERVATIVE_EXCEPTION = preservative_exception_enabled()
ANNEX1_R021 = "426e03491e10c123:B001:R021"
_LLM_SUSPECTS = ("guarded_v17_llm", "guarded_v18_vllm")  # 의심 조항을 LLM에게 묻는 전략. guarded_v18은 같은 규칙에서 이 질문만 뺐다
_TEAM_LLM = ("guarded_v18_vllm",)  # 그 질문을 OpenAI가 아니라 팀 모델 서버(vLLM)에 하는 전략
_V16_RULES = ("guarded_v16", "guarded_v17", "guarded_v17_llm", "guarded_v18", "guarded_v18_vllm")  # 한약 처방명·질병 증상 가설과 replace_broader를 쓰는 전략
# guarded_v18: guarded_v17_llm의 규칙은 그대로, 외부 LLM 질문만 뺀 전략 (광고 문구를 밖으로 보내지 않는다)
V18_STRATEGY_VERSION = "ad-copy-legal-v18-meaning-rules-no-llm" + ("-bodygate" if BODY_GATE else "")
EXAMPLE_THRESHOLD = 0.6495708227157593  # 안내서 문구 1~8호, 호간 최댓값의 95분위수


def example_ranking(bundle, query: str, original: list, threshold: float = EXAMPLE_THRESHOLD):
    """날짜·범위 필터를 통과한 판정 행만 문구 코사인 순위로 반환한다."""
    vectors = getattr(bundle, "example_vectors", None)
    meta = getattr(bundle, "example_meta", ())
    if vectors is None or not len(meta) or not original:
        return [], []
    query_vector = bundle.dense.embedder.encode_query(query)
    scores = vectors @ query_vector
    eligible = {hit.chunk_id: hit for hit in original}
    best = {}
    for item, score in zip(meta, scores):
        cid = item["chunk_id"]
        if cid in eligible and score >= threshold and (cid not in best or score > best[cid][0]):
            best[cid] = (float(score), item)
    ordered = sorted(best.items(), key=lambda pair: (-pair[1][0], pair[0]))
    return ([eligible[cid] for cid, _ in ordered],
            [{"chunk_id": cid, "phrase": item["phrase"], "source_chunk_id": item["source_chunk_id"],
              "score": score} for cid, (score, item) in ordered])


def functional_first(items: list, claim_text: str, product_category: str) -> list:
    """R012를 R021 바로 앞으로 옮기되, 다른 근거의 상대 순서는 유지한다."""
    ids = [item.chunk_id for item in items]
    if (product_category not in NON_HFF or body_change_claim(claim_text, extended=True)
            or ANNEX1_R012 not in ids or ANNEX1_R021 not in ids):
        return items
    r012_index, r021_index = ids.index(ANNEX1_R012), ids.index(ANNEX1_R021)
    if r012_index < r021_index:
        return items
    result = list(items)
    r012 = result.pop(r012_index)
    result.insert(result.index(next(item for item in result if item.chunk_id == ANNEX1_R021)), r012)
    return result


def usable_codes_for_hit(hit, annex1_codes):
    if hit.temporal_status in {"SCHEDULED", "EXPIRED"}:
        return []
    return allowed_codes(hit.document_title, _legal_citation(hit.source_span),
                         hit.chunk_id, annex1_codes)


_ANNEX1_ROW = re.compile(r"^426e03491e10c123:B001:R\d+$")
_ANNEX1_SUBITEM = re.compile(r"^\s*[가-하]\s*\.")


def citation_specificity(hit) -> int:
    """코드 근거의 구체성: 별표 1 목 행 2 > 별표 1 호 머리 행 1 > 그 밖(법 제8조제1항 각 호 등) 0.

    법 제N호와 별표 "N." 머리 행은 하위 목 코드를 모두 덮으므로, 코드만으로 중복을 거르면
    라벨이 인용하는 구체 행(R012·R019·R031 등)이 예약되지 못한다.
    """
    if not _ANNEX1_ROW.fullmatch(hit.chunk_id or ""):
        return 0
    return 2 if _ANNEX1_SUBITEM.match(getattr(hit, "text", "") or "") else 1


def reserve_judgment_hits(original, judgment, *, k: int, slots: int, codes_for_hit,
                          specificity_for_hit=lambda hit: 0, specific_first_ids=frozenset(),
                          replace_broader=False):
    """기존 판정 행·코드를 보존하고 예약 결과를 앞에, 기존 결과를 원래 순서로 둔다.

    새 코드를 먼저 예약한 뒤, 코드 지원을 잃지 않는 범위에서 더 구체적인 행을 넣는다.
    specificity_for_hit 기본값(모두 0)은 코드만 보는 이전 동작과 같다.
    specific_first_ids의 후보는 첫 단계에서 자기보다 덜 구체적인 행이 덮은 코드를 아직 없는
    코드로 본다. 예: 별표 1 "1." 머리 행이 1-가~1-라를 덮어도 좁은 가설이 찾은 가목 행을 예약한다.
    replace_broader(guarded_v16): 기존 결과가 모두 판정 행이라 뺄 자리가 없을 때, specific_first_ids 후보는
    자기보다 덜 구체적인 코드 있는 판정 행(법 제8조제1항 각 호, 별표 "N." 머리 행)을 대신할 수 있다.
    빼는 행의 코드는 남은 근거가 모두 덮어야 한다(코드 집합 보존).
    """
    keep = list(original[:k])
    reserved = []

    def add_without_losing_codes(hit, new_codes, old_codes):
        if len(keep) + len(reserved) < k:
            reserved.append(hit)
            return True
        for index in reversed(range(len(keep))):
            # 코드가 비어 있어도 적합 예외를 뒷받침할 수 있는 기존 판정 행은 보호한다.
            if is_judgment_search_candidate(keep[index].chunk_id):
                continue
            remaining = keep[:index] + keep[index + 1:] + reserved
            covered = {code for h in remaining for code in codes_for_hit(h)} | new_codes
            if old_codes <= covered:
                keep.pop(index)
                reserved.append(hit)
                return True
        if replace_broader and hit.chunk_id in specific_first_ids:
            for index in reversed(range(len(keep))):
                row = keep[index]
                if not codes_for_hit(row) or specificity_for_hit(row) >= specificity_for_hit(hit):
                    continue
                remaining = keep[:index] + keep[index + 1:] + reserved
                if old_codes <= {code for h in remaining for code in codes_for_hit(h)} | new_codes:
                    keep.pop(index)
                    reserved.append(hit)
                    return True
        return False

    # 첫 단계는 이전 전략과 동일하게 새로운 위반 코드부터 확보한다.
    for hit in judgment:
        if len(reserved) >= slots:
            break
        if hit.chunk_id in {h.chunk_id for h in keep + reserved}:
            continue
        old_codes = {code for h in keep + reserved for code in codes_for_hit(h)}
        level = specificity_for_hit(hit) if hit.chunk_id in specific_first_ids else 0
        covered_codes = {code for h in keep + reserved if specificity_for_hit(h) >= level
                         for code in codes_for_hit(h)}
        new_codes = set(codes_for_hit(hit))
        if new_codes - covered_codes:
            add_without_losing_codes(hit, new_codes, old_codes)

    # 남은 칸을 채우거나 덜 구체적인 예약 근거를 교체한다. 코드 집합은 보존한다.
    for hit in judgment:
        if hit.chunk_id in {h.chunk_id for h in keep + reserved}:
            continue
        level = specificity_for_hit(hit)
        new_codes = set(codes_for_hit(hit))
        covered_codes = {code for h in keep + reserved if specificity_for_hit(h) >= level
                         for code in codes_for_hit(h)}
        if not new_codes - covered_codes:
            continue
        old_codes = {code for h in keep + reserved for code in codes_for_hit(h)}
        if len(reserved) < slots:
            add_without_losing_codes(hit, new_codes, old_codes)
            continue
        for index in reversed(range(len(reserved))):
            if specificity_for_hit(reserved[index]) >= level:
                continue
            remaining = keep + reserved[:index] + reserved[index + 1:]
            covered = {code for h in remaining for code in codes_for_hit(h)} | new_codes
            if old_codes <= covered:
                reserved[index] = hit
                break
    selected = [*reserved, *keep]
    return selected[:k], [hit.chunk_id for hit in reserved]


def _legal_citation(span):
    """Only use a recorded clause locator; page numbers are not citations."""
    return span if span and re.search(r"제\s*\d+(?:의\d+)?조|별표|별지|부칙", span) else None


class SearchFailure(Exception):
    def __init__(self, code: str, message: str, retryable=False):
        super().__init__(message)
        self.error = SearchError(code=code, message=message, retryable=retryable)


@dataclass(frozen=True)
class _Bundle:
    version: str
    dense: DenseRetriever
    retriever: DenseRetriever | FusedRetriever
    chunks: dict[str, dict]
    registry: dict[str, dict]
    encoder_lock: threading.RLock
    judgment_ids: frozenset[str] = field(default_factory=frozenset)
    example_vectors: np.ndarray | None = None
    example_meta: list[dict] = field(default_factory=list)
    item_headings: dict[str, str] = field(default_factory=dict)  # guarded_v9 기준규격 항목 제목
    nutrients: dict[str, str] = field(default_factory=dict)  # guarded_v12 공전 영양성분 이름 → 요건 청크
    herbal: dict[str, str] = field(default_factory=dict)  # guarded_v16 한약 처방명 → 고시 별표 1 표 행 청크
    notice: dict = field(default_factory=dict)  # guarded_v17_llm 공전 원료 번호 → 고시형 원료 기능성(notice_ingredients)
    ownership_chunks: dict[str, dict] = field(default_factory=dict)


class EvidenceSearchService:
    """One runtime per corpus/configuration. Successful loads persist until exit.

    A lock prevents duplicate first loads; encoders are shared across versions
    with identical model settings. Calls using the same encoder are serialized.
    Index publication does not change a previously resolved default version.
    """

    pair_next_to_origin = False

    def __init__(self, *, index_root: Path = INDEX_ROOT, chunk_path: Path = CS.TEXT_PATH,
                 source_root: Path = ROOT, retriever: str = "fused", graph: GraphExpander | None = None,
                 use_examples: bool = True, legal_strategy: str = "v7.1"):
        if retriever not in ("dense", "fused", "neo4j_fused"):
            raise ValueError("retriever must be dense, fused or neo4j_fused")
        if legal_strategy not in LEGAL_STRATEGIES:
            raise ValueError(f"legal_strategy must be one of {LEGAL_STRATEGIES}")
        self.index_root = Path(index_root).resolve()
        self.chunk_path = Path(chunk_path).resolve()
        self.source_root = Path(source_root).resolve()
        self.retriever_name = retriever
        self._lock = threading.RLock()
        self._bundles: dict[str, _Bundle] = {}
        self._encoders: dict[str, tuple[object, threading.RLock]] = {}
        self._default_version: str | None = None
        self._manifests: dict[str, dict] = {}  # 버전을 고를 때 읽은 pgvector manifest. 색인을 준비할 때 다시 조회하지 않는다
        self._product_facts: ProductFactIndex | None = None
        self._annex1_codes = load_annex1_codes()
        self.graph = graph
        self.use_examples = use_examples
        self.legal_strategy = legal_strategy
        # SEARCH_NOISE_FILTER(기본 category,organic, off면 끔): 관련성 낮은 법령 근거 거르기 (src/retrieval/noise_filter.py)
        self.noise_filter = noise_options()
        # SEARCH_PAIR_NEXT_TO_ORIGIN=on(기본 꺼짐): 그래프 짝 조항을 맨 뒤가 아니라 출발 조항 바로 뒤에 놓는다
        self.pair_next_to_origin = pair_next_to_origin_enabled()
        # SEARCH_ATTACH_FIGURES=1(기본 꺼짐): 본문 근거 뒤에 딸린 그림 표를 붙인다 (src/retrieval/figure_attachments.py)
        self.attach_figures = figure_attachments.enabled()
        # SEARCH_ATTACH_CONTINUATION=1(기본 꺼짐): 쪽 경계에서 이어지는 이웃 청크를 붙인다 (src/retrieval/continued_chunks.py)
        self.attach_continuation = continued_chunks.enabled()
        self._figures: dict[str, dict[str, list[dict]]] = {}
        self._llm = None  # guarded_v17_llm: 첫 요청 때 만든다
        # DENSE_VECTOR_BACKEND=pgvector면 로컬 색인 폴더 없이 Agent DB 적재본으로 검색한다.
        self.use_pgvector = backend_name() == "pgvector"

    def initialize(self, index_version: str | None = None) -> "EvidenceSearchService":
        """Prewarm and pin the default; repeated initialization reuses caches."""
        with self._lock:
            bundle = self._bundle(index_version)
            self._default_version = bundle.dense.meta["index_version"]
        return self

    @property
    def active_index_version(self) -> str | None:
        """Return the response version of the already-loaded default bundle."""
        with self._lock:
            if self._default_version is None:
                return None
            bundle = self._bundles.get(self._default_version)
            return bundle.version if bundle is not None else None

    def _resolve_version(self, version):
        if version is None:
            if self._default_version is not None:
                return self._default_version
            if self.use_pgvector:
                try:
                    manifest = fetch_manifest()  # 가장 최근에 적재한 색인
                    version = manifest["index_version"]
                    self._manifests[version] = manifest
                except FileNotFoundError as exc:
                    raise SearchFailure("INDEX_NOT_FOUND", str(exc)) from exc
                except Exception as exc:
                    raise SearchFailure("INDEX_INVALID", f"Cannot read pgvector index list: {exc}") from exc
                return self._resolve_version(version)
            candidates = []
            for manifest in self.index_root.glob("*/manifest.json"):
                if "-smoke-" in manifest.parent.name:
                    continue
                try:
                    meta = json.loads(manifest.read_text(encoding="utf-8"))
                    finished = datetime.fromisoformat(meta["build"]["finished_at"])
                    if finished.utcoffset() is None:
                        continue  # Build timestamps must identify an absolute instant.
                    candidates.append((finished, manifest.parent.name))
                except (ValueError, OSError, KeyError, TypeError):
                    continue
            if not candidates:
                raise SearchFailure("INDEX_NOT_FOUND", "No complete full index; initialize with an explicit smoke version for PoC")
            version = max(candidates)[1]
        if version.startswith(_FUSED_PREFIX):
            if self.retriever_name not in ("fused", "neo4j_fused"):
                raise SearchFailure("INDEX_INVALID", "Fused index version requires the fused server configuration")
            version = version[len(_FUSED_PREFIX):]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", version) or ".." in version:
            raise SearchFailure("INDEX_INVALID", "Invalid index version")
        return version

    def _bundle(self, requested_version) -> _Bundle:
        with self._lock:
            version = self._resolve_version(requested_version)
            if version in self._bundles:
                return self._bundles[version]
            directory = self.index_root / version
            if not self.use_pgvector:
                if not directory.resolve().is_relative_to(self.index_root):
                    raise SearchFailure("INDEX_INVALID", "Index path escapes the configured root")
                if not (directory / "manifest.json").is_file():
                    raise SearchFailure("INDEX_NOT_FOUND", f"Index version is not available: {version}")
            try:
                if self.use_pgvector:
                    try:
                        manifest = self._manifests.pop(version, None) or fetch_manifest(version)
                    except FileNotFoundError as exc:
                        raise SearchFailure("INDEX_NOT_FOUND", str(exc)) from exc
                else:
                    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
                if self.retriever_name in ("fused", "neo4j_fused") and manifest.get("index_text_format") != INDEX_TEXT_FORMAT:
                    raise SearchFailure("INDEX_INVALID", "Dense index text format is outdated; rebuild the dense index")
                model_key = json.dumps(manifest["model"], sort_keys=True)
                encoder, encoder_lock = self._encoders.get(model_key, (None, threading.RLock()))
                if self.use_pgvector:  # 문서 목록은 적재 당시와 같은지 확인된 data/ 파일을 쓴다.
                    dense = DenseRetriever.from_pgvector(version, embedder=encoder, chunk_path=self.chunk_path,
                                                          manifest=manifest)
                    registry_path = REGISTRY_PATH
                else:
                    dense = DenseRetriever.load(directory, embedder=encoder, chunk_path=self.chunk_path)
                    registry_path = directory / "document_registry.csv"
                with registry_path.open(encoding="utf-8-sig", newline="") as fh:
                    registry = {row["document_id"]: row for row in csv.DictReader(fh)}
                semantic = dense
                if self.retriever_name == "neo4j_fused":
                    from src.retrieval.neo4j_cypher_retriever import from_env
                    semantic = from_env(dense)
                    semantic.expand_graph = self.graph is not None
                retriever = FusedRetriever.from_dense(semantic) if self.retriever_name in ("fused", "neo4j_fused") else dense
                actual_version = _FUSED_PREFIX + version if self.retriever_name in ("fused", "neo4j_fused") else version
                judgment_ids = frozenset(c["chunk_id"] for c in dense.chunks
                                         if is_judgment_search_candidate(c["chunk_id"]))
                # Guide examples refer to the canonical full corpus, not test corpora or smoke subsets.
                example_meta = (load_example_meta() if self.use_examples
                                and self.chunk_path == CS.TEXT_PATH.resolve() and "-smoke-" not in version else [])
                invalid = {item["chunk_id"] for item in example_meta} - judgment_ids
                if invalid:
                    raise ValueError(f"예시 대상이 판정 행 집합에 없음: {sorted(invalid)}")
                with encoder_lock:
                    example_vectors = dense.embedder.encode_documents([item["phrase"] for item in example_meta])
                bundle = _Bundle(actual_version, dense, retriever,
                                 {c["chunk_id"]: c for c in dense.chunks}, registry, encoder_lock,
                                 judgment_ids, example_vectors, example_meta,
                                 item_headings(dense.chunks) if self.legal_strategy in _V9_SELECTION else {},
                                 nutrient_requirements(dense.chunks) if self.legal_strategy in _V12_NUTRIENTS else {},
                                 herbal_names(dense.chunks) if self.legal_strategy in _V16_RULES else {},
                                 build_notice_table(dense.chunks) if self.legal_strategy in _MEANING_RULES else {},
                                 {c["chunk_id"]: c for c in CS.iter_chunks(source=self.chunk_path)})
            except SearchFailure:
                raise
            except Exception as exc:
                logger.warning("evidence index initialization failed\n%s", "".join(traceback.format_tb(exc.__traceback__)),
                               extra={"index_version": version})
                raise SearchFailure("INDEX_INVALID", f"Cannot initialize index {version}: {exc}") from exc
            # Publish only a complete bundle. Failures are never cached.
            self._encoders[model_key] = (dense.embedder, encoder_lock)
            self._bundles[version] = bundle
            if requested_version is None:
                self._default_version = version
            logger.info("evidence index ready", extra={"index_version": actual_version,
                        "retriever": self.retriever_name, "corpus": dense.meta.get("corpus"),
                        "metadata": dense.meta.get("metadata")})
            return bundle

    @staticmethod
    def _validate_filters(request):
        if set(request.filters) - {"chunkTypes"}:
            raise SearchFailure("UNSUPPORTED_FILTER", "Only filters.chunkTypes is supported")
        types = request.filters.get("chunkTypes", [])
        if (not isinstance(types, list)
                or any(not isinstance(t, str) or t not in CS.RETRIEVAL_CHUNK_TYPES for t in types)):
            raise SearchFailure("INVALID_REQUEST", "filters.chunkTypes must be a list of supported chunk type strings")

    def _figure_index(self, bundle):
        """본문 청크 ID → 딸린 그림 표 청크. 색인 버전마다 한 번만 만든다."""
        if bundle.version not in self._figures:
            self._figures[bundle.version] = figure_attachments.figure_index(
                (bundle.ownership_chunks or bundle.chunks).values())
        return self._figures[bundle.version]

    def _evidence(self, hit, target, bundle):
        try:
            chunk = bundle.chunks[hit.chunk_id]
            text = chunk["text"]
            path = chunk["source_path"]
            if (not isinstance(text, str) or not text.strip() or hit.text != text
                    or not isinstance(path, str) or not path.strip()):
                raise ValueError("Empty or mismatched original quote/source")
            if hit.source_path != path or hit.source_page != chunk.get("source_page") or hit.source_span != chunk.get("source_span"):
                raise ValueError("Search hit location differs from its original chunk")
            if not (self.source_root / path).is_file():
                raise ValueError("Stored source document is unavailable")
            registry = bundle.registry.get(chunk["document_id"], {})
            span = chunk.get("source_span") or None
            citation = _legal_citation(span) if target == "LEGAL_PROVISION" else None
            display_page = chunk.get("source_page")
            display_span = span
            if chunk.get("document_id") == "48310e25251a7f7a" and display_page is not None:
                display_span = re.sub(r"^page\s+\d+", f"자료 순번 {display_page} (원문 쪽 아님)", span or "")
                display_page = None
            return Evidence(
                evidenceType=target, documentId=chunk["document_id"], chunkId=hit.chunk_id,
                documentTitle=registry.get("title") or hit.document_title,
                documentVersion=registry.get("version") or None, citation=citation,
                quote=text, quoteStartOffset=0, quoteEndOffset=len(text),
                source={"url": source_url(chunk, self.source_root), "path": path,
                        "page": display_page, "span": display_span},
                effectiveFrom=hit.effective_from, effectiveTo=hit.effective_to,
                temporalStatus=hit.temporal_status, applicability="UNVERIFIED",
                conditions=scope_conditions(path) + (["유효 여부 미확인"]
                    if target == "LEGAL_PROVISION" and hit.temporal_status == "UNKNOWN" else [])
                    + (evidence_notes(hit.chunk_id)
                       if target == "LEGAL_PROVISION" and EVIDENCE_NOTES else []),
                score={"retrieval": float(hit.score), "rerank": None},
                evidencePaths=([EvidencePath.model_validate(p) for p in hit.observed_paths] or
                               [seed_path(hit, registry.get("title") or hit.document_title, citation,
                                          "LEGAL_PROVISION" if target == "LEGAL_PROVISION" else "CHUNK")])
                              if self.retriever_name == "neo4j_fused" else [],
                hierarchy=build_hierarchy(hit.chunk_id, bundle.ownership_chunks or bundle.chunks,
                                          bundle.registry, self.source_root) if target == "LEGAL_PROVISION" else None)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise SearchFailure("SOURCE_VERIFICATION_FAILED", f"Cannot verify chunk {hit.chunk_id}: {exc}") from exc

    def _search_target(self, bundle, parsed, target, query, audit=None, progress=None):
        """원 질의는 전체 범위, 확장 질의는 법령 판정 행 집합 안에서만 검색한다."""
        k = parsed.topK[target]
        depth = max(k, RERANK_DEPTH)
        options = dict(k=depth, scope=_SCOPES[target], as_of_date=parsed.asOfDate,
                       date_policy=parsed.datePolicy, filters=parsed.filters)
        if target == "LEGAL_PROVISION" and _is_legal_information_question(parsed.claim.text):
            # Advertising judgment reservations and citation-first sorting bury
            # directly relevant notice pages and exceptions for legal questions.
            with bundle.encoder_lock:
                hits = bundle.retriever.search(query, **options)
            if self.noise_filter:
                hits = self._drop_noise(hits, bundle, parsed, audit)
            if progress is not None:
                progress.found(target, self._progress_method(), hits, [], {})
            return [replace(hit, rank=rank) for rank, hit in enumerate(hits[:k], start=1)]
        v10 = self.legal_strategy in _V10_QUERIES
        v14 = self.legal_strategy in ("guarded_v14", *_V16_RULES)
        v16 = self.legal_strategy in _V16_RULES
        v17 = self.legal_strategy in _V17
        legal = target == "LEGAL_PROVISION"
        narrow = (V17_NARROW_RULES if v17 else V16_NARROW_RULES if v16 else V14_NARROW_RULES if v14
                  else V10_NARROW_RULES if v10 else None)
        # v17은 v16까지의 가설을 상한 없이 받아 자기 순서로 3개를 고른다.
        limit = 10 if v17 else 3
        expansions = ((hypothesis_queries_v10 if v10 else hypothesis_queries if self.legal_strategy in _GUARDED
                       else legal_queries)(
            parsed.claim.text, parsed.product.productCategory) if target == "LEGAL_PROVISION" else [])
        nutrient_target = (nutrient_claim_target(parsed.claim.text, bundle.nutrients)
                           if target == "LEGAL_PROVISION" and self.legal_strategy in _V12_NUTRIENTS else None)
        if self.legal_strategy in ("guarded_v13", "guarded_v14", *_V16_RULES):
            expansions = nutrient_queries_v13(expansions, nutrient_target is not None, limit=limit)
        if v16 and legal:
            expansions = medical_queries_v16(parsed.claim.text, parsed.product.productCategory, expansions,
                                             bundle.herbal, limit=limit)
        if v17 and legal:
            recognized = self._recognized_functions(parsed)
            notice = None
            if self.legal_strategy in _MEANING_RULES and not recognized:
                notice = self._notice_functions(bundle, parsed)
            expansions = queries_v17(parsed.claim.text, parsed.product.productCategory, expansions,
                                     nutrient_claim=nutrient_target is not None,
                                     recognized=recognized or (notice.firm if notice else ()), herbal=bundle.herbal)
            if self.legal_strategy in _MEANING_RULES:
                expansions = rule_queries(parsed.claim.text, expansions, parsed.product.productCategory,
                                          recognized or (notice.firm if notice else ()),
                                          conditional=notice.conditional if notice else (),
                                          main_ingredients=parsed.product.mainIngredients or (),
                                          product_name=parsed.product.title or "",
                                          misread_fix=RULE_MISREAD_FIX)
                added_rule_names = RULE_NAMES if RULE_MISREAD_FIX else RULE_NAMES - {"ingredient_efficacy_confusion"}
                narrow = frozenset(narrow) | added_rule_names
                if self.legal_strategy in _LLM_SUSPECTS:
                    expansions = llm_fallback_queries(parsed.claim.text, parsed.product.productCategory, expansions,
                                                      narrow, self._llm_hypothesizer(),
                                                      recognized=self._recognized_functions(parsed))
                narrow = frozenset(narrow) | {q.rule for q in expansions
                                              if is_llm_rule(q.rule) or q.rule == LLM_FUNCTIONAL_RULE}
        elif v14 and target == "LEGAL_PROVISION":
            expansions = medical_queries_v14(parsed.claim.text, parsed.product.productCategory, expansions)
        subset_rankings = {}
        llm_base_top = None  # guarded_v17_llm: LLM 없이 v17이 맨 앞에 둘 판정 행 (LLM 가설이 밀어내지 않게 지킨다)
        if progress is not None and target == "LEGAL_PROVISION":
            progress.queries(query, expansions)
        with bundle.encoder_lock:
            hits = bundle.retriever.search(query, **options)
            if target == "LEGAL_PROVISION" and self.noise_filter:
                hits = self._drop_noise(hits, bundle, parsed, audit)
            subset_started = time.perf_counter()
            judgment = []
            example_hits = []
            if target == "LEGAL_PROVISION" and bundle.judgment_ids:
                subset_options = options | {"k": len(bundle.judgment_ids),
                                            "allowed_chunk_ids": bundle.judgment_ids}
                subset_rankings = {"original": bundle.retriever.search(query, **subset_options)}
                for derived in expansions:
                    subset_rankings[derived.rule] = self._derived_ranking(bundle, derived, subset_options)
                ranked, example_hits = example_ranking(bundle, query, subset_rankings["original"])
                if ranked:
                    subset_rankings["examples"] = ranked
                if self.legal_strategy in _MEANING_RULES:
                    dropped, llm_base_top = self._drop_covered_llm(subset_rankings, bundle, narrow)
                    if dropped:
                        expansions = [q for q in expansions if q.rule not in dropped]
                        narrow = frozenset(narrow) - dropped
                judgment = (rrf_fuse(subset_rankings, k=len(bundle.judgment_ids))
                            if len(subset_rankings) > 1 else subset_rankings["original"])
            subset_ms = round((time.perf_counter() - subset_started) * 1000, 1) if target == "LEGAL_PROVISION" else None
        if progress is not None:
            progress.found(target, self._progress_method(), hits, judgment, subset_rankings)
        if target == "LEGAL_PROVISION":
            # Stable sort: within each existing applicability/judgment tier,
            # prefer a recorded clause to a page-only notice. Never invent one.
            hits = sorted(hits, key=lambda hit: _legal_citation(hit.source_span) is None)
            if self.legal_strategy in _GUARDED:
                said = any(q.rule == LLM_FUNCTIONAL_RULE for q in expansions)  # LLM이 효능을 말한다고 답함
                gate = (partial(r012_eligible_llm, llm_functional=said) if self.legal_strategy in _MEANING_RULES
                        else r012_eligible_v17 if v17 else r012_eligible)
                def eligible(hit, source="original"):
                    if progress is not None:
                        progress.examining(hit.chunk_id)
                    if not gate(hit, parsed.claim.text, parsed.product.productCategory):
                        if audit is not None:
                            audit.record(hit.chunk_id,target,"LEGAL_GUARD","R012_CONDITION_NOT_MET",hit=hit,source=source)
                        return False
                    if self._product_conflict(hit, parsed):
                        if audit is not None:
                            audit.record(hit.chunk_id,target,"LEGAL_GUARD","PRODUCT_CONFLICT",hit=hit,source=source)
                        return False
                    return True
                hits = [hit for hit in hits if eligible(hit)]
                heads = (narrow_query_heads_v17(subset_rankings, judgment, narrow, self._head_counts()) if v17
                         else narrow_query_heads(subset_rankings, judgment, narrow))
                if any(is_llm_rule(name) for name in subset_rankings):
                    heads = llm_first_heads(subset_rankings, llm_base_top, heads)
                if audit is not None:
                    audit.removed(judgment,heads,target,"NARROWING","JUDGMENT_NARROWING","judgment")
                judgment = [hit for hit in heads if eligible(hit,"judgment")]
        v9 = target == "LEGAL_PROVISION" and self.legal_strategy in _V9_SELECTION
        if v9 and self.legal_strategy in _V12_NUTRIENTS:
            ordered = prioritize_scoped_v12(hits, parsed.product.productCategory, nutrient_target)
        else:
            ordered = (prioritize_scoped if v9 else prioritize)(hits, parsed.product.productCategory)
        specific_first = (narrow_head_ids_v17(subset_rankings, narrow, self._head_counts()) if v17
                          else narrow_head_ids(subset_rankings, narrow) if self.legal_strategy in _GUARDED
                          else frozenset())
        selected, reserved = (reserve_judgment_hits(ordered, judgment, k=k, slots=JUDGMENT_SLOTS,
            codes_for_hit=lambda hit: usable_codes_for_hit(hit, self._annex1_codes),
            specificity_for_hit=citation_specificity, specific_first_ids=specific_first,
            replace_broader=self.legal_strategy in _V16_RULES)
                              if target == "LEGAL_PROVISION" and judgment else (ordered[:k], []))
        if target == "LEGAL_PROVISION" and self.legal_strategy in _GUARDED:
            selected = (preserve_exception_keep_top if v9 else preserve_exception)(
                selected, subset_rankings.get("nutrition_function_exception", []),
                lambda hit: usable_codes_for_hit(hit, self._annex1_codes))
        if v9:
            selected = attach_item_heading(selected, bundle.item_headings,
                                           lambda cid, rank: self._structural_hit(bundle, parsed, cid, rank))
        if target == "LEGAL_PROVISION" and self.legal_strategy in _V11_REFERENCES:
            selected = self._attach_reference(bundle, parsed, query, options, selected,audit=audit,
                                              progress=progress)
        if target == "LEGAL_PROVISION" and self.legal_strategy in _V12_NUTRIENTS:
            selected = self._attach_nutrient_standard(bundle, parsed, selected)
        if target == "LEGAL_PROVISION" and self.legal_strategy in _MEANING_RULES:
            selected = self._attach_notice_standard(bundle, parsed, selected)
        if target == "LEGAL_PROVISION" and v14:
            selected = self._attach_hff_term(bundle, parsed, options, selected)
        if target == "LEGAL_PROVISION" and v16:
            selected = self._attach_herbal_name(bundle, parsed, selected)
        if target == "LEGAL_PROVISION" and v17:
            # 식당 예외(별표 1 비고)는 위반 코드가 없어 예약되지 않으므로 질의 상위 예외 행을 덧붙인다.
            selected = attach_exception_rows(selected, subset_rankings.get(RESTAURANT_RULE[0], []),
                                             lambda hit: usable_codes_for_hit(hit, self._annex1_codes))
        if target == "LEGAL_PROVISION" and self.legal_strategy in _MEANING_RULES:
            # 규칙이 켜졌는데 그 행이 예약에서 밀렸으면 덧붙인다(7차 요청). 3호 가설 → R012(T35-01 등, 문지기 통과 때만),
            # 4-라·성 기능 5-자·5-아 규칙 → 그 행, '인정받은 + 질병' 5-자 → R032(1호 뒤, 팀 결정 2026-12-14).
            forced = forced_rule_names(parsed.claim.text, subset_rankings)
            must = {DIRECT_RULE_CHUNKS[name] for name in forced}
            if FUNCTIONAL_RULES & set(subset_rankings) and r012_eligible_llm(
                    SimpleNamespace(chunk_id=ANNEX1_R012), parsed.claim.text, parsed.product.productCategory,
                    llm_functional=LLM_FUNCTIONAL_RULE in subset_rankings):
                must.add(ANNEX1_R012)
            present = {hit.chunk_id for hit in selected}
            for name, hits_ in subset_rankings.items():
                for hit in hits_[:1] if name in forced else hits_ if name in FUNCTIONAL_RULES else []:
                    if hit.chunk_id in must and hit.chunk_id not in present:
                        selected = [*selected, hit]
                        present.add(hit.chunk_id)
            if (INGREDIENT_FUNCTIONAL and parsed.product.productCategory in NON_HFF
                    and "ingredient_efficacy_confusion" in subset_rankings
                    and ANNEX1_R012 not in present):
                r012 = next((hit for hit in subset_rankings.get("original", [])
                             if hit.chunk_id == ANNEX1_R012), None)
                if r012 is not None:
                    selected = [*selected, r012]
                    present.add(ANNEX1_R012)
            for chunk_id in missed_rows(parsed.claim.text, parsed.product.mainIngredients,
                                        single_ingredient=SINGLE_INGREDIENT, medicine_inclusion=MEDICINE_INCLUSION):
                row = next((hit for hit in subset_rankings.get("original", []) if hit.chunk_id == chunk_id), None)
                if row is not None and chunk_id not in present:
                    selected = [*selected, row]
                    present.add(chunk_id)
            # LLM이 고른 예외 행(위반 코드 없음)은 예약되지 않으므로 질의 1위 예외 행을 덧붙인다.
            for name, ranking in subset_rankings.items():
                if is_llm_exception(name):
                    selected = attach_exception_rows(selected, ranking,
                                                     lambda hit: usable_codes_for_hit(hit, self._annex1_codes), limit=1)
            if (PRESERVATIVE_EXCEPTION and mentions_preservative(parsed.claim.text)
                    and UNUSED_ADDITIVE_EXCEPTION not in {hit.chunk_id for hit in selected}):
                # 별표 1 판정 행이 아니라 고시 항목이라 판정 후보 순위에 없다. 날짜·범위 정책을 거쳐 ID로 가져온다.
                exception = self._structural_hit(bundle, parsed, UNUSED_ADDITIVE_EXCEPTION, len(selected) + 1)
                if exception is not None:
                    selected = [*selected, exception]
        if target == "LEGAL_PROVISION" and self.legal_strategy in _GUARDED:
            # 덧붙이기 단계(조항 인용·항목 제목 등)가 다시 들여온 행도 거른다.
            before_guard = selected
            selected = [hit for hit in selected if not self._product_conflict(hit, parsed)]
            if audit is not None:
                audit.removed(before_guard,selected,target,"LEGAL_GUARD","PRODUCT_CONFLICT")
        if target == "LEGAL_PROVISION" and self.noise_filter & {CATEGORY, ORGANIC}:
            # 판정 행 예약·덧붙이기로 들어온 근거도 제품 분류·광고 문구로 한 번 더 거른다.
            for reason in (("LEGAL_GUARD", "PRODUCT_CONFLICT"), ("NARROWING", "JUDGMENT_NARROWING")):
                before_noise = selected
                selected = [hit for hit in selected if self._unrelated_document(hit, bundle, parsed) != reason]
                if audit is not None:
                    audit.removed(before_noise,selected,target,*reason)
        if audit is not None:
            audit.removed(hits,selected,target,"FINAL_SELECTION","SELECTION_NOT_RETAINED")
            audit.removed(judgment,selected,target,"FINAL_SELECTION","SELECTION_NOT_RETAINED","judgment")
        if (FUNCTIONAL_FIRST and target == "LEGAL_PROVISION" and self.legal_strategy in _MEANING_RULES
                and parsed.product.productCategory in NON_HFF):
            selected = functional_first(selected, parsed.claim.text, parsed.product.productCategory)
        logger.info("evidence search queries", extra={"request_id": parsed.requestId, "target": target,
                    "search_strategy": strategy_version(self.legal_strategy),
                    "derived_query_rules": [q.rule for q in expansions],
                    "candidate_count": len(hits), "judgment_candidates": len(judgment),
                    "judgment_search_ms": subset_ms, "reserved_chunk_ids": reserved,
                    "example_hits": example_hits, "examples_sha256": examples_sha256(),
                    "example_threshold": EXAMPLE_THRESHOLD})
        return [replace(hit, rank=rank) for rank, hit in enumerate(
            selected, start=1)]

    def _derived_ranking(self, bundle, derived, subset_options) -> list:
        """가설 질의 하나의 판정 행 순위. guarded_v17_llm의 LLM 목 가설은 그 목의 별표 1 행을 바로 넣는다(6차 '나')."""
        if self.legal_strategy in _MEANING_RULES and (is_llm_rule(derived.rule) or derived.rule in RULE_NAMES):
            chunk = direct_chunk(derived.rule, self._llm_hypothesizer().chunks)
            if chunk is not None and chunk in bundle.judgment_ids:
                direct = bundle.retriever.search(derived.text, **(subset_options | {"allowed_chunk_ids": {chunk}}))
                if direct:
                    return direct
        return bundle.retriever.search(derived.text, **subset_options)

    def _drop_covered_llm(self, rankings: dict, bundle, narrow) -> tuple[set[str], object]:
        """guarded_v17_llm: LLM 가설이 가리키는 목 행을 LLM 없이도 v17이 예약 후보 상위(예약 자리 수)에 두면 그 가설을 뺀다.
        LLM 없이 v17이 맨 앞에 둘 판정 행도 돌려준다(남은 LLM 가설이 이 행을 예약에서 밀어내지 않게 지킨다, D04-02-RW).

        v17이 이미 찾은 행(예: 8호 나목 R041)을 같은 코드의 다른 행(8호 가목 R040)이 밀어내지 않게 한다(D38-01).
        코드가 하나인 목 행만 센다. 호 머리 행(제1호 R002 = 1-가~라)은 그 목을 찾은 것이 아니다(6차 A61-02).
        """
        base = {name: hits for name, hits in rankings.items() if not (is_llm_rule(name) or is_llm_exception(name))}
        fused = rrf_fuse(base, k=len(bundle.judgment_ids)) if len(base) > 1 else base["original"]
        heads = narrow_query_heads_v17(base, fused, narrow, self._head_counts())
        covered = set()
        for hit in heads[:JUDGMENT_SLOTS]:
            codes = usable_codes_for_hit(hit, self._annex1_codes)
            if len(codes) == 1:
                covered.add(codes[0])
        dropped = {name for name in rankings if is_llm_rule(name) and name[len("llm:"):].split("#")[0] in covered}
        for name in dropped:
            del rankings[name]
        return dropped, (heads[0] if heads else None)

    def _head_counts(self) -> dict[str, int] | None:
        return LLM_HEAD_COUNTS if self.legal_strategy in _MEANING_RULES else None

    def _llm_hypothesizer(self) -> LlmHypothesizer:
        if self._llm is None:
            self._llm = TeamHypothesizer() if self.legal_strategy in _TEAM_LLM else LlmHypothesizer()
        return self._llm

    def _recognized_functions(self, parsed) -> list[str]:
        """guarded_v17: 건강기능식품 인정번호의 인정 기능 문장. 모르거나 원본이 없으면 빈 목록(가설 끔).

        법령 검색 실패로 올리지 않는다. 원본이 없는 환경은 PRODUCT_FACT 대상이 따로 실패로 보고한다.
        """
        recognition_no = (parsed.product.identifiers or {}).get("recognitionNo")
        if parsed.product.productCategory != "HEALTH_FUNCTIONAL_FOOD" or not recognition_no:
            return []
        with self._lock:
            if self._product_facts is None:
                try:
                    self._product_facts = ProductFactIndex(self.source_root)
                except ProductFactSourceMissing:
                    logger.warning("product facts unavailable; unrecognized_function hypothesis off",
                                   extra={"request_id": parsed.requestId})
                    return []
            return [fact.factText for fact in self._product_facts.lookup(recognition_no) if fact.factText]

    def _notice_functions(self, bundle, parsed):
        """guarded_v17_llm: 인정번호로 인정 기능을 못 찾은 건강기능식품의 고시형 원료 기능성(notice_ingredients).

        주원료 목록으로 찾고, 목록이 비면 제품명·광고 문구에서 엄격하게 찾는다. 못 찾으면 None(가설 끔).
        질병 문구에는 쓰지 않는다(1호가 우선, legal_llm_fallback.disease_context).
        """
        if (parsed.product.productCategory != "HEALTH_FUNCTIONAL_FOOD" or not bundle.notice
                or disease_context(parsed.claim.text)):
            return None
        return match_notice(bundle.notice, parsed.product.mainIngredients, parsed.product.title, parsed.claim.text)

    def _attach_notice_standard(self, bundle, parsed, selected):
        """고시형 원료 기능성으로 비교했으면 그 원료의 공전 요건 청크를 근거로 덧붙인다(최대 2개, 순위 뒤).

        판정 단계·사람이 어떤 기능 문장으로 4-나·5-아를 비교했는지 확인하게 한다. 인정번호 기능이 있으면 하지 않는다.
        """
        if self._recognized_functions(parsed):
            return selected
        notice = self._notice_functions(bundle, parsed)
        if notice is None:
            return selected
        have = {hit.chunk_id for hit in selected}
        added = []
        for chunk_id in notice.chunk_ids:
            if len(added) == 2:
                break
            if chunk_id in have:
                continue
            made = self._structural_hit(bundle, parsed, chunk_id, len(selected) + len(added) + 1)
            if made is not None:
                added.append(made)
        if added:
            logger.info("notice ingredient standard attached",
                        extra={"request_id": parsed.requestId, "chunk_ids": [h.chunk_id for h in added]})
        return [*selected, *added]

    def _unrelated_document(self, hit, bundle, parsed):
        """SEARCH_NOISE_FILTER의 문서 거르기에 걸리면 탈락 기록 (단계, 사유), 아니면 None.

        category: 일반식품 광고에 어린이 기호식품 법령·자료 → 제품 불일치.
        organic: 유기·친환경을 말하지 않는 광고에 친환경농어업법 문서 → 관련성 낮음.
        """
        document_id = hit.chunk_id.split(":", 1)[0]
        registry = getattr(bundle, "registry", None) or {}  # 문서 목록표가 없으면 검색 결과의 제목을 쓴다
        title = registry.get(document_id, {}).get("title") or hit.document_title
        if CATEGORY in self.noise_filter and category_mismatch(title, parsed.product.productCategory):
            return ("LEGAL_GUARD", "PRODUCT_CONFLICT")
        if ORGANIC in self.noise_filter and organic_unrelated(title, parsed.claim.text):
            return ("NARROWING", "JUDGMENT_NARROWING")
        return None

    def _drop_noise(self, hits, bundle, parsed, audit=None):
        """원 질의 법령 후보에서 관련성 낮은 후보를 뺀다 (SEARCH_NOISE_FILTER). 빠진 자리는 뒤 순위 후보가 채운다.

        single_list·organic은 진행 기록에 '관련성 낮음'(JUDGMENT_NARROWING)으로, category는 제품 불일치로 남긴다.
        """
        kept = []
        for hit in hits:
            if SINGLE_LIST in self.noise_filter and single_list(hit):
                reason = ("NARROWING", "JUDGMENT_NARROWING")
            elif reason := self._unrelated_document(hit, bundle, parsed):
                pass
            else:
                kept.append(hit)
                continue
            if audit is not None:
                audit.record(hit.chunk_id, "LEGAL_PROVISION", *reason, hit=hit, source="original")
        return kept

    def _product_conflict(self, hit, parsed) -> bool:
        """건강기능식품 건에 제3호(건강기능식품이 아닌 것…)만 가리키는 근거인지."""
        return codes_conflict_with_product(usable_codes_for_hit(hit, self._annex1_codes),
                                           parsed.product.productCategory)

    def _attach_reference(self, bundle, parsed, query, options, selected, audit=None, progress=None):
        """guarded_v11: 선택 결과가 그래프 REFERENCES로 가리키는 조항 중 1개를 덧붙인다.

        예: 별표 1 제4호 다목("제2조 각 호의 사항을 …") → 시행령 제2조 제1호~제5호 중 광고 문구에 맞는 호
        (legal_reference_v11 규칙). 규칙이 없는 인용은 광고 문구와 가까운 순으로 고른다.
        그래프 장애·검증 실패는 확장 생략이다(검색 실패 아님).
        """
        lookup = getattr(self.graph, "referenced_provisions", None)
        if lookup is None or not selected:
            return selected
        try:
            links = lookup([hit.chunk_id for hit in selected])
        except Exception as exc:  # noqa: BLE001 - graph trouble must not fail evidence search
            logger.warning("graph reference expansion failed\n%s", "".join(traceback.format_tb(exc.__traceback__)),
                           extra={"request_id": parsed.requestId})
            return selected
        present = {hit.chunk_id for hit in selected}
        if progress is not None:
            for link in links:
                progress.looking(link.origin_chunk_id)
                progress.examining(link.chunk_id, graph=True)
        rejected_reasons, observed_hits = {}, {}
        @optional_audit
        def finish_audit(accepted=None):
            if audit is None:
                return
            for link in links:
                if link.chunk_id == accepted:
                    continue
                reason = ("DUPLICATE" if link.chunk_id in present else
                          "CHUNK_NOT_FOUND" if link.chunk_id not in bundle.chunks else
                          rejected_reasons.get(link.chunk_id) or "SELECTION_NOT_RETAINED")
                audit.record(link.chunk_id,"LEGAL_PROVISION","GRAPH_EXPANSION",reason,
                    source="graph",origin=link.origin_chunk_id,hit=observed_hits.get(link.chunk_id))
        targets = frozenset(link.chunk_id for link in links if link.chunk_id not in present
                            and link.chunk_id in bundle.chunks)
        if not targets:
            finish_audit()
            return selected
        chosen = select_cited_item(parsed.claim.text, targets)
        if chosen is not None:
            order = [chosen]
        else:  # 고르는 규칙이 없는 인용: 광고 문구와 가까운 순
            with bundle.encoder_lock:
                order_hits = bundle.retriever.search(query, **(options | {"k": len(targets), "allowed_chunk_ids": targets}))
                order = [hit.chunk_id for hit in order_hits]
                observed_hits = {hit.chunk_id:hit for hit in order_hits}
            if audit is not None:
                for cid in targets - set(order):
                    rejected_reasons[cid] = self._graph_policy_reason(bundle,parsed,bundle.chunks[cid]) or "SELECTION_NOT_RETAINED"
        for chunk_id in order:
            made = self._structural_hit(bundle, parsed, chunk_id, len(selected) + 1)
            if made is not None:
                if self.retriever_name == "neo4j_fused":
                    link = next(link for link in links if link.chunk_id == chunk_id)
                    origin_hit = next(h for h in selected if h.chunk_id == link.origin_chunk_id)
                    try:
                        origin = self._evidence(origin_hit, "LEGAL_PROVISION", bundle)
                        target = self._evidence(made, "LEGAL_PROVISION", bundle)
                    except SearchFailure:
                        rejected_reasons[chunk_id] = "SOURCE_UNVERIFIABLE"
                        continue
                    path = EvidencePath(originChunkId=origin.evidencePaths[0].originChunkId, targetChunkId=target.chunkId,
                        steps=[*origin.evidencePaths[0].steps,
                            PathStep(kind="RELATION", id="REFERENCES", label="인용 조항 →",
                                     fromId=origin.chunkId, toId=target.chunkId, direction="OUTGOING"),
                            PathStep(kind="CHUNK", id=target.chunkId, nodeType="LEGAL_PROVISION",
                                     label=f"{target.documentTitle} {target.citation or ''}".strip())])
                    made = replace(made, observed_paths=(path.model_dump(),))
                logger.info("graph reference attached", extra={"request_id": parsed.requestId,
                            "chunk_id": chunk_id, "rule_selected": chosen is not None,
                            "candidates": sorted(targets)})
                if progress is not None:
                    origin_id = next((link.origin_chunk_id for link in links if link.chunk_id == chunk_id), None)
                    if origin_id is not None:
                        progress.hop(origin_id, "REFERENCES", chunk_id)
                finish_audit(chunk_id)
                return [*selected, made]
            if audit is not None:
                rejected_reasons[chunk_id] = self._graph_policy_reason(bundle,parsed,bundle.chunks[chunk_id]) or "SOURCE_UNVERIFIABLE"
        finish_audit()
        return selected

    @staticmethod
    def _graph_policy_reason(bundle, parsed, chunk):
        """Explain an existing rejected graph proposal; never choose a candidate."""
        from src.retrieval.bm25_retriever import in_scope
        try:
            if not in_scope(chunk,_SCOPES["LEGAL_PROVISION"]):
                return "OUT_OF_SCOPE"
            if parsed.filters.get("chunkTypes") and chunk.get("chunk_type") not in parsed.filters["chunkTypes"]:
                return "CHUNK_TYPE_FILTERED"
            r = bundle.retriever
            if not candidate_indices([chunk],r.statuses,_SCOPES["LEGAL_PROVISION"],temporal_metadata=r.temporal_metadata,
                                     as_of_date=parsed.asOfDate,date_policy=parsed.datePolicy,filters=parsed.filters):
                return "DATE_POLICY_EXCLUDED"
        except Exception as exc:  # diagnostics must not turn an optional proposal into a failed search
            audit_failure("graph_policy_reason",exc)
            return "GRAPH_CANDIDATE_ERROR"
        return None

    def _attach_hff_term(self, bundle, parsed, options, selected):
        """guarded_v14: 건강기능식품이 아닌 제품이 '건강기능식품' 문구를 쓰면 그 문구 사용 조항 1개를 덧붙인다.

        고시 제2조 세목은 판정 행 집합 밖이라 가설 질의로는 닿지 않는다. 고정 질의(조항 문장)로 전체 법령 범위를
        검색해 상위 5개 중 판정 행이 아니고 조·호·목 인용이 있는 첫 결과를 붙인다. 청크 ID는 쓰지 않는다.
        """
        if not hff_term_claim(parsed.claim.text, parsed.product.productCategory):
            return selected
        present = {hit.chunk_id for hit in selected}
        with bundle.encoder_lock:
            hits = bundle.retriever.search(HFF_TERM_QUERY, **(options | {"k": 5}))
        for hit in hits:
            if (hit.chunk_id in present or hit.chunk_id in bundle.judgment_ids
                    or _legal_citation(hit.source_span) is None):
                continue
            made = self._structural_hit(bundle, parsed, hit.chunk_id, len(selected) + 1)
            if made is not None:
                made = replace(made, retrieval_methods=hit.retrieval_methods, graph_pairs=hit.graph_pairs,
                               graph_pair_details=hit.graph_pair_details)
                return selected + [made]
        return selected

    def _attach_herbal_name(self, bundle, parsed, selected):
        """guarded_v16: 광고 문구에 한약 처방명(고시 별표 1)이 나오면 그 이름이 적힌 표 행 1개를 덧붙인다.

        고르는 기준은 유사도가 아니라 이름 일치다. legal_recall_v16 모듈 설명 참고.
        """
        match = herbal_match_v17 if self.legal_strategy in _V17 else herbal_match
        chunk_id = match(parsed.claim.text, bundle.herbal)
        if chunk_id is None or chunk_id in {hit.chunk_id for hit in selected}:
            return selected
        made = self._structural_hit(bundle, parsed, chunk_id, len(selected) + 1)
        if made is None:
            return selected
        logger.info("herbal name row attached", extra={"request_id": parsed.requestId, "chunk_id": chunk_id,
                    "rule": HERBAL_RULE[0]})
        return [*selected, made]

    def _attach_nutrient_standard(self, bundle, parsed, selected):
        """guarded_v12: 건강기능식품이 아닌 광고의 영양성분 기능 표시에 공전 '제품의 요건' 1개를 덧붙인다.

        근거는 시행령 별표 1 제3호 가목(공전에서 정한 영양성분의 기능·함량 표시는 예외)이다.
        legal_standard_v12 모듈 설명 참고.
        """
        chunk_id = nutrient_exception_target(parsed.claim.text, parsed.product.productCategory, bundle.nutrients)
        if chunk_id is None or chunk_id in {hit.chunk_id for hit in selected}:
            return selected
        made = self._structural_hit(bundle, parsed, chunk_id, len(selected) + 1)
        if made is None:
            return selected
        logger.info("nutrient standard attached", extra={"request_id": parsed.requestId, "chunk_id": chunk_id})
        return [*selected, made]

    def _structural_hit(self, bundle, parsed, chunk_id, rank):
        """구조로 찾은 청크를 날짜·범위 정책과 원문 검증을 거쳐 SearchHit로 만든다. 통과 못 하면 None."""
        r = bundle.retriever
        chunk = bundle.chunks.get(chunk_id)
        if chunk is None or not candidate_indices([chunk], r.statuses, _SCOPES["LEGAL_PROVISION"],
                                                  temporal_metadata=r.temporal_metadata, as_of_date=parsed.asOfDate,
                                                  date_policy=parsed.datePolicy, filters=parsed.filters):
            return None
        hit = replace(make_hit(chunk, rank, 0.0, r.titles, r.statuses, r.temporal_metadata, parsed.asOfDate),
                      score_kind="NOT_SCORED")
        try:
            self._evidence(hit, "LEGAL_PROVISION", bundle)
        except SearchFailure:
            logger.warning("structural hit source unverifiable", extra={"chunk_id": chunk_id})
            return None
        return hit

    def _graph_pairs(self, bundle, parsed, hits, mapped, audit=None, progress=None) -> list[Evidence]:
        """Append provisions linked to retrieved ones by one violation type in the graph.

        Graph results never replace vector results or change their relative order. The caller
        puts pairs last, or right after their origin with SEARCH_PAIR_NEXT_TO_ORIGIN=on. Each pair keeps the
        same date/scope/filter policy and source verification, inherits its origin's
        retrieval score, and names the origin in supportingSources. Any graph or
        verification problem drops only that pair.
        """
        if self.graph is None or not hits:
            return []
        links = []
        for h in hits:
            details = {(d[0],d[1]):d[2:] for d in h.graph_pair_details}
            links.extend(GraphLink(h.chunk_id, cid, code, *details.get((cid,code), (None,None)))
                         for cid, code in h.graph_pairs)
        try:
            # BM25-only seeds still need enrichment. Official vector seeds already carry their links.
            pending = [h.chunk_id for h in hits if "neo4j-vector-cypher" not in h.retrieval_methods]
            if self.graph is not None and pending:
                links.extend(self.graph.paired_provisions(pending))
        except Exception as exc:  # noqa: BLE001 - graph trouble must not fail evidence search
            logger.warning("graph expansion failed\n%s", "".join(traceback.format_tb(exc.__traceback__)),
                           extra={"request_id": parsed.requestId})
        origin_hits = {hit.chunk_id: hit for hit in hits}
        origins = {item.chunkId: item for item in mapped}
        order = {hit.chunk_id: i for i, hit in enumerate(hits)}
        seen, out = set(origin_hits), []
        # 검색에 쓴 검색기와 같은 판 상태·시행일·제목. Dense·Fused·BM25 모두 이 속성을 가진다.
        r = bundle.retriever
        for link in sorted(links, key=lambda link: (order.get(link.origin_chunk_id, len(order)), link.chunk_id)):
            chunk = bundle.chunks.get(link.chunk_id)
            if progress is not None:
                progress.looking(link.origin_chunk_id)
                progress.examining(link.chunk_id, graph=True)
            def rejected(reason):
                if audit is not None:
                    audit.record(link.chunk_id,"LEGAL_PROVISION","GRAPH_EXPANSION",reason,source="graph",
                        origin=link.origin_chunk_id,inherited_score=getattr(origin_hits.get(link.origin_chunk_id),"score",None))
            if link.chunk_id in seen or link.origin_chunk_id not in origins or chunk is None:
                rejected("DUPLICATE" if link.chunk_id in seen else "ORIGIN_NOT_SELECTED" if link.origin_chunk_id not in origins else "CHUNK_NOT_FOUND")
                continue
            try:
                if not candidate_indices([chunk], r.statuses, _SCOPES["LEGAL_PROVISION"],
                                         temporal_metadata=r.temporal_metadata, as_of_date=parsed.asOfDate,
                                         date_policy=parsed.datePolicy, filters=parsed.filters):
                    from src.retrieval.bm25_retriever import in_scope
                    rejected("OUT_OF_SCOPE" if not in_scope(chunk,_SCOPES["LEGAL_PROVISION"]) else
                        "CHUNK_TYPE_FILTERED" if parsed.filters.get("chunkTypes") and chunk.get("chunk_type") not in parsed.filters["chunkTypes"]
                        else "DATE_POLICY_EXCLUDED")
                    continue
                hit = make_hit(chunk, len(hits) + len(out) + 1, origin_hits[link.origin_chunk_id].score,
                               r.titles, r.statuses, r.temporal_metadata, parsed.asOfDate)
                evidence = self._evidence(hit, "LEGAL_PROVISION", bundle)
            except SearchFailure:
                rejected("SOURCE_UNVERIFIABLE")
                logger.warning("graph pair source unverifiable", extra={"chunk_id": link.chunk_id})
                continue
            except Exception as exc:  # noqa: BLE001 - 짝 하나의 문제로 법령 검색 전체를 실패시키지 않는다
                rejected("GRAPH_CANDIDATE_ERROR")
                logger.warning("graph pair skipped\n%s", "".join(traceback.format_tb(exc.__traceback__)),
                               extra={"chunk_id": link.chunk_id})
                continue
            origin = origins[link.origin_chunk_id]
            seen.add(link.chunk_id)
            if progress is not None:
                progress.hop(link.origin_chunk_id, "DEFINED_BY", link.chunk_id)
            out.append(evidence.model_copy(update={"supportingSources": [SupportingSource(
                documentId=origin.documentId, chunkId=origin.chunkId, source=origin.source)],
                "evidencePaths": [pair_path(origin, evidence, link.code, link.name, link.rule_version)]
                                 if self.retriever_name == "neo4j_fused" else []}))
        logger.info("graph expansion", extra={"request_id": parsed.requestId, "graph": self.graph.name if self.graph else "VectorCypherRetriever",
                    "links": [vars(link) for link in links], "added": [item.chunkId for item in out]})
        return out

    def annex_items(self, request: SearchRequest | dict, head_chunk_ids: list[str]) -> SearchResult:
        """구조 조회: 별표 1 호 머리행 청크에 딸린 목 행을 LEGAL_PROVISION 후보로 돌려준다 (보완 검색용).

        질의 유사도를 쓰지 않는다. 별표 1 코드표에서 머리행과 같은 문서이고 머리행이 허용하는 코드 중 하나만
        가진 청크(목 행)를 청크 ID 순서로 고른 후, 그래프 짝 조항과 같은 날짜·범위 정책과 원문 검증을 거친다.
        각 목 행의 supportingSources에는 출발한 머리행이 들어간다. 요청은 LEGAL_PROVISION만 대상으로 해야 하며
        색인 버전은 요청 값을 그대로 쓴다. 기존 search_evidence() 동작은 바꾸지 않는다.
        """
        raw = request.model_dump() if isinstance(request, SearchRequest) else request
        try:
            parsed = SearchRequest.model_validate(raw)
            self._validate_filters(parsed)
            if list(parsed.searchTargets) != ["LEGAL_PROVISION"]:
                raise SearchFailure("INVALID_REQUEST", "annex_items supports only searchTargets=[LEGAL_PROVISION]")
            bundle = self._bundle(parsed.indexVersion)
        except ValidationError as exc:
            return _failed(raw, SearchError(code="INVALID_REQUEST", message=str(exc), retryable=False))
        except SearchFailure as exc:
            return _failed(raw, exc.error)
        r = bundle.retriever
        results, seen = [], set()
        for head_id in head_chunk_ids:
            head_codes = self._annex1_codes.get(head_id) or []
            head_chunk = bundle.chunks.get(head_id)
            if len(head_codes) < 2 or head_chunk is None:
                continue  # 호 머리행이 아니거나 색인에 없는 청크
            document = head_id.rsplit(":", 2)[0]
            items = sorted(cid for cid, codes in self._annex1_codes.items()
                           if cid != head_id and cid.rsplit(":", 2)[0] == document
                           and len(codes) == 1 and codes[0] in head_codes)
            try:
                origin = self._evidence(make_hit(head_chunk, 0, 0.0, r.titles, r.statuses, r.temporal_metadata,
                                                 parsed.asOfDate), "LEGAL_PROVISION", bundle)
            except SearchFailure:
                logger.warning("annex head source unverifiable", extra={"chunk_id": head_id})
                continue
            for cid in items:
                chunk = bundle.chunks.get(cid)
                if cid in seen or chunk is None:
                    continue
                if not candidate_indices([chunk], r.statuses, _SCOPES["LEGAL_PROVISION"],
                                         temporal_metadata=r.temporal_metadata, as_of_date=parsed.asOfDate,
                                         date_policy=parsed.datePolicy, filters=parsed.filters):
                    continue
                try:
                    hit = make_hit(chunk, len(results) + 1, 0.0, r.titles, r.statuses, r.temporal_metadata,
                                   parsed.asOfDate)
                    evidence = self._evidence(hit, "LEGAL_PROVISION", bundle)
                except SearchFailure:
                    logger.warning("annex item source unverifiable", extra={"chunk_id": cid})
                    continue
                seen.add(cid)
                results.append(evidence.model_copy(update={"supportingSources": [SupportingSource(
                    documentId=origin.documentId, chunkId=origin.chunkId, source=origin.source)]}))
        logger.info("annex item lookup", extra={"request_id": parsed.requestId, "head_chunk_ids": head_chunk_ids,
                    "added": [item.chunkId for item in results]})
        status = TargetStatus(status="FOUND" if results else "NO_MATCH", count=len(results), failure=None)
        return SearchResult(requestId=parsed.requestId, sentenceId=parsed.claim.sentenceId,
            asOfDate=parsed.asOfDate, datePolicy=parsed.datePolicy, indexVersion=bundle.version,
            status=status.status, targetStatuses={"LEGAL_PROVISION": status}, results=results, failure=None)

    def hop_items(self, request: SearchRequest | dict, base_chunk_ids: list[str],
                  exclude: list[str] | tuple = (), *, filter_hubs: bool = False) -> SearchResult:
        """3홉 확장(비OpenAI): 찾은 법령 조항이 REFERENCES로 가리키는 인용 조항을 LEGAL_PROVISION 후보로 돌려준다.

        재검색 루프가 회차마다 아직 따라가지 않은 법령 조항을 출발점으로 호출한다(review_retry). annex_items와 같은 규칙:
        그래프에서 인용 조항을 찾아 같은 날짜·범위 정책과 원문 검증을 거치고, 검증을 통과한 것만 돌려준다.
        출발 조항마다 최대 HOP_REF_CAP개. supportingSources·evidencePaths에 출발 조항과 3홉 경로를 담는다.
        exclude(이미 응답에 있는 chunkId)는 다시 돌려주지 않고, 출발 조항별 상한에도 세지 않는다.
        그래프가 없거나(self.graph) REFERENCES가 없으면 빈 결과다. 그래프 장애는 빈 결과로, 검색 실패가 아니다.
        요청은 LEGAL_PROVISION만 대상으로 해야 하며 기존 search_evidence() 동작은 바꾸지 않는다.
        """
        raw = request.model_dump() if isinstance(request, SearchRequest) else request
        try:
            parsed = SearchRequest.model_validate(raw)
            self._validate_filters(parsed)
            if list(parsed.searchTargets) != ["LEGAL_PROVISION"]:
                raise SearchFailure("INVALID_REQUEST", "hop_items supports only searchTargets=[LEGAL_PROVISION]")
            bundle = self._bundle(parsed.indexVersion)
        except ValidationError as exc:
            return _failed(raw, SearchError(code="INVALID_REQUEST", message=str(exc), retryable=False))
        except SearchFailure as exc:
            return _failed(raw, exc.error)

        def empty() -> SearchResult:
            status = TargetStatus(status="NO_MATCH", count=0, failure=None)
            return SearchResult(requestId=parsed.requestId, sentenceId=parsed.claim.sentenceId,
                asOfDate=parsed.asOfDate, datePolicy=parsed.datePolicy, indexVersion=bundle.version,
                status="NO_MATCH", targetStatuses={"LEGAL_PROVISION": status}, results=[], failure=None)

        lookup = getattr(self.graph, "referenced_provisions", None)
        base = list(dict.fromkeys(cid for cid in base_chunk_ids if cid))
        if lookup is None or not base:
            return empty()
        try:
            links = lookup(base)  # 그래프 확장기가 장애 시 빈 목록을 돌려준다 (예외 아님)
        except Exception as exc:  # noqa: BLE001 - 그래프 장애는 검색을 막지 않는다
            logger.warning("hop reference expansion failed\n%s", "".join(traceback.format_tb(exc.__traceback__)),
                           extra={"request_id": parsed.requestId})
            return empty()
        r = bundle.retriever
        filtered = _hop_scope_list_ids(links, bundle.chunks) if filter_hubs else set()
        present, seen, per_origin, results = set(base) | set(exclude or ()), set(), {}, []
        for link in links:
            cid = link.chunk_id
            if cid in filtered:
                continue
            chunk = bundle.chunks.get(cid)
            origin_chunk = bundle.chunks.get(link.origin_chunk_id)
            if cid in present or cid in seen or chunk is None or origin_chunk is None:
                continue
            if per_origin.get(link.origin_chunk_id, 0) >= HOP_REF_CAP:
                continue
            if not candidate_indices([chunk], r.statuses, _SCOPES["LEGAL_PROVISION"],
                                     temporal_metadata=r.temporal_metadata, as_of_date=parsed.asOfDate,
                                     date_policy=parsed.datePolicy, filters=parsed.filters):
                continue
            try:
                origin = self._evidence(make_hit(origin_chunk, 0, 0.0, r.titles, r.statuses, r.temporal_metadata,
                                                 parsed.asOfDate), "LEGAL_PROVISION", bundle)
                hit = make_hit(chunk, len(results) + 1, 0.0, r.titles, r.statuses, r.temporal_metadata,
                               parsed.asOfDate)
                evidence = self._evidence(hit, "LEGAL_PROVISION", bundle)
            except SearchFailure:
                logger.warning("hop item source unverifiable", extra={"chunk_id": cid})
                continue
            per_origin[link.origin_chunk_id] = per_origin.get(link.origin_chunk_id, 0) + 1
            seen.add(cid)
            results.append(evidence.model_copy(update={"supportingSources": [SupportingSource(
                documentId=origin.documentId, chunkId=origin.chunkId, source=origin.source)],
                "evidencePaths": [reference_path(origin, evidence, link.code)]}))
        logger.info("hop reference lookup", extra={"request_id": parsed.requestId, "base": base,
                    "added": [item.chunkId for item in results]})
        status = TargetStatus(status="FOUND" if results else "NO_MATCH", count=len(results), failure=None)
        return SearchResult(requestId=parsed.requestId, sentenceId=parsed.claim.sentenceId,
            asOfDate=parsed.asOfDate, datePolicy=parsed.datePolicy, indexVersion=bundle.version,
            status=status.status, targetStatuses={"LEGAL_PROVISION": status}, results=results, failure=None)

    def _progress_method(self) -> str:
        return {"neo4j_fused": "vector_cypher+bm25_rrf", "fused": "dense+bm25_rrf"}.get(self.retriever_name,
                                                                                          self.retriever_name)

    @staticmethod
    def _describer(bundle):
        """chunkId → 화면 표시용 짧은 이름. 원문은 넣지 않는다."""
        def describe(chunk_id):
            chunk = bundle.chunks.get(chunk_id) or {}
            title = (bundle.registry.get(chunk.get("document_id"), {}).get("title")
                     or chunk.get("document_title") or None)
            span = chunk.get("source_span") or None
            return {"chunkId": chunk_id, "label": _legal_citation(span) or span or title, "title": title}
        return describe

    def search_evidence(self, request: SearchRequest | dict, on_progress=None) -> SearchResult:
        """Validate, search each target, and return a typed contract response.

        on_progress(event)를 주면 실시간 경로 추적 진행 기록을 내보낸다 (src/retrieval/progress.py).
        기록 쪽 오류는 검색 결과에 영향을 주지 않는다.
        """
        progress = ProgressReporter(on_progress)
        raw = request.model_dump() if isinstance(request, SearchRequest) else request
        try:
            parsed = SearchRequest.model_validate(raw)
            self._validate_filters(parsed)
        except ValidationError as exc:
            return _failed(raw, SearchError(code="INVALID_REQUEST", message=str(exc), retryable=False))
        except SearchFailure as exc:
            return _failed(raw, exc.error)
        logger.info("evidence search request", extra={"run_id": parsed.runId, "request_id": parsed.requestId,
                    "stage": parsed.stage, "as_of_date": parsed.asOfDate})
        bundle = None
        if any(target in _SCOPES for target in parsed.searchTargets):
            try:
                bundle = self._bundle(parsed.indexVersion)
            except SearchFailure as exc:
                return _failed(raw, exc.error)
            progress.describe = self._describer(bundle)
        statuses, results, failures = {}, [], []
        audit = CandidateAuditCollector(parsed.requestId, listener=progress.dropped if progress.enabled else None,
                                        describe=self._describer(bundle) if bundle is not None else None)
        query = parsed.claim.text + ("\n" + parsed.claim.context if parsed.claim.context else "")
        for target in parsed.searchTargets:
            try:
                if target == "PRODUCT_FACT":
                    recognition_no = (parsed.product.identifiers or {}).get("recognitionNo")
                    if parsed.product.productCategory == "HEALTH_FUNCTIONAL_FOOD" and recognition_no:
                        with self._lock:
                            if self._product_facts is None:
                                try:
                                    self._product_facts = ProductFactIndex(self.source_root)
                                except ProductFactSourceMissing as exc:
                                    # 데이터가 없는 환경: '제품 사실 없음'으로 숨기지 않고 대상 실패로 보고한다
                                    raise SearchFailure("SOURCE_NOT_FOUND", str(exc)) from exc
                            facts = self._product_facts.lookup(recognition_no, limit=parsed.topK[target])
                    else:
                        facts = []
                    statuses[target] = TargetStatus(status="FOUND" if facts else "NO_MATCH", count=len(facts), failure=None)
                    results.extend(facts)
                    continue
                if target not in _SCOPES:
                    raise SearchFailure("UNSUPPORTED_TARGET", f"This provider does not support {target}")
                hits = self._search_target(bundle, parsed, target, query,audit=audit,progress=progress)
                mapped = []
                for hit in hits:
                    try:
                        mapped.append(self._evidence(hit,target,bundle))
                    except SearchFailure:
                        audit.record(hit.chunk_id,target,"SOURCE_VERIFICATION","SOURCE_UNVERIFIABLE",hit=hit)
                        raise
                if target == "LEGAL_PROVISION":
                    mapped = _merge_verified_notice_duplicates(mapped)
                    # 검색기가 topK 위에 일부러 덧붙인 필수 근거(R012·R032·인용 조항 등)는 자르지 않는다.
                    # topK는 판 중복을 합쳐 모자란 만큼 더 넓게 찾아 채울 때의 상한으로만 쓴다.
                    requested = parsed.topK[target]
                    fetch, latest = requested, hits
                    seen_hits = {hit.chunk_id: hit for hit in hits}
                    while len(mapped) < requested and len(latest) >= fetch:
                        fetch *= 2
                        expanded = parsed.model_copy(update={"topK": {**parsed.topK, target: fetch}})
                        latest = self._search_target(bundle, expanded, target, query, audit=audit, progress=progress)
                        known = {item.chunkId for item in mapped} | {
                            source.chunkId for item in mapped for source in item.supportingSources}
                        added = [self._evidence(hit, target, bundle) for hit in latest if hit.chunk_id not in known]
                        for hit in latest:
                            seen_hits.setdefault(hit.chunk_id, hit)
                        # 이미 고른 근거가 앞에 있으므로 새로 채운 것만 잘린다.
                        mapped = _merge_verified_notice_duplicates([*mapped, *added])[:requested]
                    hits = list(seen_hits.values())
                    selected_ids = {item.chunkId for item in mapped}
                    selected_hits = [hit for hit in hits if hit.chunk_id in selected_ids]
                    pairs = self._graph_pairs(bundle, parsed, selected_hits, mapped, audit=audit, progress=progress)
                    mapped = place_pairs_after_origins(mapped, pairs) if self.pair_next_to_origin else [*mapped, *pairs]
                    mapped = _merge_verified_notice_duplicates(mapped)
                if self.attach_figures:
                    mapped = figure_attachments.attach(mapped, self._figure_index(bundle))
                if self.attach_continuation:
                    mapped = continued_chunks.attach(mapped, bundle.ownership_chunks or bundle.chunks)
                for item in mapped:
                    progress.selected(item)
                statuses[target] = TargetStatus(status="FOUND" if mapped else "NO_MATCH", count=len(mapped), failure=None)
                results.extend(mapped)
                continue
            except SearchFailure as exc:
                error = exc.error
            except TimeoutError as exc:
                error = SearchError(code="TIMEOUT", message=str(exc) or "Search timed out", retryable=True)
            except Exception as exc:
                logger.warning("evidence target search failed\n%s", "".join(traceback.format_tb(exc.__traceback__)),
                               extra={"target": target, "request_id": parsed.requestId})
                error = SearchError(code="SEARCH_ERROR", message=type(exc).__name__, retryable=True)
            statuses[target] = TargetStatus(status="FAILED", count=0, failure=error)
            failures.append(TargetFailure(target=target, **error.model_dump()))
            progress.emit("CANDIDATES_FOUND", "FAILED",
                          data={"target": CANDIDATE_KINDS.get(target, target), "code": error.code})
        if len(failures) == len(statuses):
            status = "FAILED"
        elif failures:
            status = "PARTIAL"
        else:
            status = "FOUND" if results else "NO_MATCH"
        response = SearchResult(requestId=parsed.requestId, sentenceId=parsed.claim.sentenceId,
            asOfDate=parsed.asOfDate, datePolicy=parsed.datePolicy,
            indexVersion=bundle.version if bundle else ("structured-recognition-v1" if "PRODUCT_FACT" in parsed.searchTargets else None),
            status=status, targetStatuses=statuses, results=results,
            failure=Failure(code="TARGET_FAILURE", failures=failures) if failures else None,
            candidateAudit=audit.finish({(item.evidenceType,item.chunkId) for item in results}))
        progress.finished(results)
        logger.info("evidence search completed", extra={"run_id": parsed.runId, "request_id": parsed.requestId,
                    "status": status, "index_version": response.indexVersion,
                    "target_statuses": {key: value.model_dump() for key, value in statuses.items()}})
        return response


def strategy_version(legal_strategy: str) -> str:
    """법령 검색 전략 이름 → 기록용 전략 버전 문자열."""
    version = {"guarded_v8": V8_STRATEGY_VERSION, "guarded_v9": V9_STRATEGY_VERSION,
            "guarded_v10": f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}",
            "guarded_v11": f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1",
            "guarded_v12": f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1+{V12_STRATEGY_VERSION}",
            "guarded_v13": (f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1+{V12_STRATEGY_VERSION}"
                            f"+{V13_STRATEGY_VERSION}"),
            "guarded_v14": (f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1+{V12_STRATEGY_VERSION}"
                            f"+{V13_STRATEGY_VERSION}+{V14_STRATEGY_VERSION}"),
            "guarded_v16": (f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1+{V12_STRATEGY_VERSION}"
                            f"+{V13_STRATEGY_VERSION}+{V14_STRATEGY_VERSION}+{V16_STRATEGY_VERSION}"),
            "guarded_v17": (f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1+{V12_STRATEGY_VERSION}"
                            f"+{V13_STRATEGY_VERSION}+{V14_STRATEGY_VERSION}+{V16_STRATEGY_VERSION}"
                            f"+{V17_STRATEGY_VERSION}"),
            "guarded_v17_llm": (f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1+{V12_STRATEGY_VERSION}"
                                f"+{V13_STRATEGY_VERSION}+{V14_STRATEGY_VERSION}+{V16_STRATEGY_VERSION}"
                                f"+{V17_STRATEGY_VERSION}+{LLM_STRATEGY_VERSION}"),
            "guarded_v18": (f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1+{V12_STRATEGY_VERSION}"
                            f"+{V13_STRATEGY_VERSION}+{V14_STRATEGY_VERSION}+{V16_STRATEGY_VERSION}"
                            f"+{V17_STRATEGY_VERSION}+{V18_STRATEGY_VERSION}"),
            "guarded_v18_vllm": (f"{V9_STRATEGY_VERSION}+{V10_STRATEGY_VERSION}+graph-references-v1"
                                 f"+{V12_STRATEGY_VERSION}+{V13_STRATEGY_VERSION}+{V14_STRATEGY_VERSION}"
                                 f"+{V16_STRATEGY_VERSION}+{V17_STRATEGY_VERSION}+{LLM_STRATEGY_VERSION}-team-model"),
            }.get(legal_strategy, STRATEGY_VERSION)
    if legal_strategy in _MEANING_RULES:
        if FUNCTIONAL_FIRST:
            version += "+functional-first-v1"
        if RULE_MISREAD_FIX:
            version += "+rule-misread-v1"
        if INGREDIENT_FUNCTIONAL:
            version += "+ingredient-functional-v1"
        if SINGLE_INGREDIENT:
            version += "+single-ingredient-v1"
        if MEDICINE_INCLUSION:
            version += "+medicine-inclusion-v1"
        if PRESERVATIVE_EXCEPTION:
            version += "+preservative-exception-v1"
    if EVIDENCE_NOTES:
        version += "+evidence-notes-v1"
    return version


def llm_first_heads(rankings: dict, base_top, heads: list, limit: int = 2) -> list:
    """guarded_v17_llm 예약 순서: LLM 목 가설 1위(최대 2개) → LLM 없이 v17이 맨 앞에 둘 행 → 나머지.

    LLM이 고른 목이 숫자 가설(4-가·4-다)에 자리를 내주지 않게 앞에 두되(6차 A45-02), v17의 첫 행은 지킨다.
    """
    llm_heads = [hits[0] for name, hits in rankings.items() if is_llm_rule(name) and hits][:limit]
    ordered = [*llm_heads, *([base_top] if base_top is not None else []), *heads]
    seen = set()
    return [hit for hit in ordered if not (hit.chunk_id in seen or seen.add(hit.chunk_id))]


def _failed(raw, error: SearchError) -> SearchResult:
    raw = raw if isinstance(raw, Mapping) else {}
    claim = raw.get("claim") if isinstance(raw.get("claim"), Mapping) else {}
    targets = raw.get("searchTargets")
    targets = [t for t in targets if isinstance(t, str)] if isinstance(targets, list) else []
    statuses = {target: TargetStatus(status="FAILED", count=0, failure=error) for target in targets}
    def text(value):
        return value if isinstance(value, str) else None

    try:
        as_of_date = parse_date(raw.get("asOfDate")).isoformat()
    except (ValueError, TypeError):
        as_of_date = None
    logger.warning("evidence search failed", extra={"request_id": text(raw.get("requestId")),
                   "run_id": text(raw.get("runId")), "error_code": error.code,
                   "requested_index_version": text(raw.get("indexVersion"))})
    return SearchResult(requestId=text(raw.get("requestId")), sentenceId=text(claim.get("sentenceId")),
        asOfDate=as_of_date, datePolicy=raw.get("datePolicy") if raw.get("datePolicy") in ("IN_FORCE", "FUTURE_PRECHECK") else None,
        status="FAILED", indexVersion=None, targetStatuses=statuses, results=[],
        failure=Failure(code=error.code, failures=[TargetFailure(target=None, **error.model_dump())]))


_runtime_lock = threading.RLock()
_services: dict[tuple, EvidenceSearchService] = {}
_active_service: EvidenceSearchService | None = None


def _service(index_root=INDEX_ROOT, chunk_path=CS.TEXT_PATH, source_root=ROOT, retriever="fused",
             graph_expansion=False, use_examples=True, legal_strategy="v7.1"):
    key = (Path(index_root).resolve(), Path(chunk_path).resolve(), Path(source_root).resolve(), retriever,
           graph_expansion, use_examples, legal_strategy)
    if key not in _services:
        _services[key] = EvidenceSearchService(index_root=key[0], chunk_path=key[1], source_root=key[2], retriever=key[3],
                                               graph=graph_expander_from_env() if graph_expansion else None,
                                               use_examples=use_examples, legal_strategy=legal_strategy)
    return _services[key]


def initialize_search(index_version: str | None = None, *, index_root: Path = INDEX_ROOT,
                      chunk_path: Path = CS.TEXT_PATH, source_root: Path = ROOT,
                      retriever: str = "fused", graph_expansion: bool = False,
                      use_examples: bool = True, legal_strategy: str = "v7.1") -> EvidenceSearchService:
    """Prewarm once at startup and select the process-local default service.

    Configuration/index errors raise SearchFailure at startup. Request-time
    errors instead become FAILED SearchResult values. Calls with the same
    configuration reuse existing bundles and encoders, including on rewarm.
    graph_expansion=True appends graph-paired provisions (src/retrieval/graph_expansion.py)
    when Neo4j is configured; graph outages only skip that step.
    """
    global _active_service
    with _runtime_lock:
        service = _service(index_root, chunk_path, source_root, retriever, graph_expansion,
                           use_examples, legal_strategy)
        service.initialize(index_version)
        if service.graph is not None:
            # 첫 요청이 그래프 연결 시간을 떠안지 않게 미리 연결한다. 실패해도 검색은 준비된 상태다
            service.graph.paired_provisions(["__warmup__"])
        _active_service = service
        return service


def search_evidence(request: SearchRequest | dict, on_progress=None) -> SearchResult:
    """Search one sentence using the prewarmed service or lazy fused default.

    on_progress(event): 실시간 경로 추적 진행 기록을 받을 콜백 (선택).
    """
    global _active_service
    with _runtime_lock:
        if _active_service is None:
            _active_service = _service()
        service = _active_service
    return service.search_evidence(request, on_progress=on_progress)
