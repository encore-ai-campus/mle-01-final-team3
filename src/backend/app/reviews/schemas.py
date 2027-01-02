"""검토 흐름 요청 모델. JSON 필드는 camelCase (CamelModel).

- 검토 요청 (POST /api/v1/reviews)
- Agent 완료 통지 (POST /internal/v1/review-runs/{runId}/completion), 설계서 6장 '연동 방향'

빈 값 규칙 (설계서 6장): 필드 누락·null·빈 문자열·공백만 있는 문자열은 빈 값이다.
필수 필드가 빈 값이면 422 VALIDATION_ERROR, fieldErrors code=REQUIRED.
null을 허용하는 필드에 빈 문자열·공백을 보내면 INVALID (없으면 null로 보낸다).
"""

import re
import json
import logging
from typing import Annotated, Literal

from pydantic import AfterValidator, BeforeValidator, Field, ValidationInfo, field_validator, field_serializer, model_validator

from app.core.schemas import CamelModel, Text


def _audit_failure(operation,exc):
    try:
        logging.getLogger(__name__).warning("candidate audit failed operation=%s error_type=%s",operation,type(exc).__name__)
    except Exception:
        pass


ProductCategory = Literal["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"]
Channel = Literal["DETAIL_PAGE", "SNS", "BANNER"]  # 게시 채널: 상세페이지·SNS·배너
Decision = Literal["SUITABLE", "UNSUITABLE"]

# DB 칼럼 길이를 넘는 값은 저장 단계에서 500이 나므로 입력에서 422(INVALID)로 막는다.
TITLE_MAX = 200  # reviews.title String(200)
RECHECK_TEXT_MAX = 2000  # 재심의할 문구. 화면 입력란의 제한과 같다
ERROR_CODE_MAX = 50  # review_runs.error_code String(50)
# 가드레일 v3 입력 상한 (Agent 입력 스키마와 같다). 넘으면 잘라내지 않고 422
AD_TEXT_MAX = 2000  # 최초 광고 원문. 화면 입력란의 제한과 같다
INGREDIENT_COUNT_MAX = 50  # 원재료 개수. 제품에 표시된 전체 원재료를 받는다
INGREDIENT_MAX = 200  # 원재료 한 항목. '혼합제제(정제염, …)'처럼 괄호 안 하위 원료까지
PRODUCT_FACT_MAX = 100  # 내용량·소비기한. reviews.net_weight·shelf_life String(100)
REQUEST_CHARS_MAX = 8000  # 한 요청에 들어 있는 문자열 길이 합계


def _no_blank(v: str | None) -> str | None:
    if v is not None and not v.strip():
        raise ValueError("빈 문자열 대신 null을 보내야 합니다")
    return v


# null을 허용하는 문자열. 빈 문자열·공백은 받지 않는다.
OptText = Annotated[str | None, AfterValidator(_no_blank)]
# 내용량·소비기한. 길이 제한은 문자열에만 건다 (null에 걸면 500)
FactText = Annotated[Annotated[str, Field(max_length=PRODUCT_FACT_MAX)] | None, AfterValidator(_no_blank)]


def _total_chars(value) -> int:
    if isinstance(value, str):
        return len(value)
    if isinstance(value, dict):
        return sum(_total_chars(k) + _total_chars(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return sum(_total_chars(v) for v in value)
    return 0


def check_request_chars(model: CamelModel) -> None:
    """여러 칸에 나눠 넣은 긴 입력도 막는다. 칸마다 상한이 있어도 합계를 한 번 더 본다."""
    if _total_chars(model.model_dump()) > REQUEST_CHARS_MAX:
        raise ValueError(f"입력 내용이 너무 깁니다. 모두 합쳐 {REQUEST_CHARS_MAX:,}자까지 보낼 수 있습니다")


# ---------- 검토 요청 ----------

# 건강기능식품 기능성원료 인정번호. 개별인정형 자료의 표기('제2023-40호', 'New제2007-13호',
# '기능성원료인정제2021-5호', '2023-40')를 받아 YYYY-N으로 바꾼다. Agent 조회기(product_fact_lookup)와 같은 규칙.
RECOGNITION_NO = re.compile(r"(?:기능성원료인정)?\s*(?:New)?\s*제?\s*(\d{4})\s*-\s*(\d+)\s*호?", re.I)


def normalize_recognition_no(raw: str) -> str:
    m = RECOGNITION_NO.fullmatch(raw.strip())
    if not m:
        raise ValueError("인정번호는 2023-40 또는 제2023-40호 형식이어야 합니다")
    return f"{m.group(1)}-{int(m.group(2))}"


class ReviewCreate(CamelModel):
    title: Annotated[Text, Field(max_length=TITLE_MAX)]  # 제품명
    product_category: ProductCategory
    channel: Channel  # 게시 채널 (필수)
    main_ingredients: Annotated[
        list[Annotated[Text, Field(max_length=INGREDIENT_MAX)]], Field(max_length=INGREDIENT_COUNT_MAX)
    ] = []  # 주요 원료명 (선택). 빈 문자열 원료는 422
    recognition_no: OptText = None  # 기능성원료 인정번호 (선택, 건강기능식품만). 저장·전달은 YYYY-N
    net_weight: FactText = None  # 실제 내용량 (선택, 예: 400g)
    shelf_life: FactText = None  # 실제 소비기한 (선택, 예: 제조일로부터 6개월)
    text: Annotated[Text, Field(max_length=AD_TEXT_MAX)]  # 광고 문구 원문
    attachment_ids: list[str] = []  # POST /attachments로 올린 파일 ID

    @model_validator(mode="after")
    def _request_chars(self):
        check_request_chars(self)
        return self

    @field_validator("recognition_no")
    @classmethod
    def _recognition_no(cls, v: str | None, info: ValidationInfo) -> str | None:
        if v is None:
            return None
        # 제품군이 형식 오류면 info.data에 없다. 그때는 제품군 오류만 보여준다.
        category = info.data.get("product_category")
        if category is not None and category != "HEALTH_FUNCTIONAL_FOOD":
            raise ValueError("인정번호는 건강기능식품에만 넣을 수 있습니다")
        return normalize_recognition_no(v)


Emphasis = Literal["원재료", "맛", "섭취 편의", "제조 방식", "제품 특징", "인정 기능성"]
NeededInfoCode = Literal["MAIN_INGREDIENT", "APPROVED_FUNCTION", "PRODUCT_FEATURE", "INTAKE_METHOD", "ORIGIN_MANUFACTURING"]
PRODUCT_INFO_MAX = 500  # 추가 제품 정보 한 항목


class SuggestRequest(CamelModel):
    """[문구 추천받기]. 모두 선택이며, 본문 없이 보내도 된다. 이전 추천 문구는 백엔드가 저장된 것을 Agent에 보낸다."""

    emphasis_points: list[Emphasis] = []  # 강조할 내용. '인정 기능성'은 건강기능식품만 (router.py에서 검사)
    base_copy: Annotated[Text, Field(max_length=RECHECK_TEXT_MAX)] | None = None  # 바탕 문구. 새로 추천받으면 null
    additional_product_info: dict[NeededInfoCode, Annotated[Text, Field(max_length=PRODUCT_INFO_MAX)]] = {}
    skipped_info: list[NeededInfoCode] = []  # [이 내용 빼고 추천받기]로 뺀 정보. Agent에 보내 그 주장을 빼고 만들게 하고, 기록에도 남긴다

    @model_validator(mode="after")
    def _request_chars(self):
        check_request_chars(self)
        return self

    @field_validator("emphasis_points", "skipped_info")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))


class DraftRequest(CamelModel):
    """재심의할 문구 입력란 임시 저장. 다 지운 상태도 그대로 복원할 수 있게 빈 문자열을 받는다."""

    item_index: Annotated[int, Field(ge=0, le=2)]  # 고른 추천 문구 순서 (0부터)
    text: Annotated[str, Field(max_length=RECHECK_TEXT_MAX)]


class RecheckRequest(CamelModel):
    """[이 문구로 재심의]. text를 보내지 않으면(null 포함) AI 추천 문구 그대로 재심의한다."""

    text: Annotated[Text, Field(max_length=RECHECK_TEXT_MAX)] | None = None  # 사용자가 직접 수정한 최종 문구


# ---------- Agent 완료 통지 ----------


class HierarchyNode(CamelModel):
    id: Text
    node_type: Literal["DOCUMENT", "ARTICLE", "PARAGRAPH", "ITEM", "SUBITEM", "APPENDIX", "CHUNK"]
    label: Text
    document_id: Text
    parent_id: OptText = None
    article: int | str | None = None
    paragraph: int | str | None = None
    item: int | str | None = None
    subitem: int | str | None = None
    source_page: Annotated[int, Field(ge=1)] | None = None
    source_span: OptText = None
    document_version: OptText = None


class HierarchyEdge(CamelModel):
    type: Literal["PARENT", "BELONGS_TO_DOCUMENT"]
    from_id: Text
    to_id: Text
    direction: Literal["OUTGOING"]
    basis: Literal["CHUNK_METADATA"]


class EvidenceHierarchy(CamelModel):
    document_id: Text
    target_chunk_id: Text
    nodes: Annotated[list[HierarchyNode], Field(min_length=2, max_length=33)]
    edges: list[HierarchyEdge]
    complete: bool
    issues: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ownership(self):
        nodes = {n.id:n for n in self.nodes}
        if (len(nodes) != len(self.nodes) or self.document_id not in nodes or self.target_chunk_id not in nodes
                or nodes[self.document_id].node_type != "DOCUMENT"
                or nodes[self.document_id].parent_id is not None
                or any(n.document_id != self.document_id for n in self.nodes)):
            raise ValueError("invalid hierarchy nodes")
        for edge in self.edges:
            if (edge.from_id not in nodes or edge.to_id not in nodes or edge.from_id == edge.to_id
                    or nodes[edge.from_id].parent_id != edge.to_id
                    or (edge.type == "BELONGS_TO_DOCUMENT") != (edge.to_id == self.document_id)):
                raise ValueError("invalid hierarchy edge")
        if self.complete:
            observed = {(e.from_id,e.to_id) for e in self.edges}
            if self.issues:
                raise ValueError("complete hierarchy cannot contain issues")
            for node in self.nodes:
                current, seen = node.id, set()
                while current != self.document_id:
                    if current in seen or current not in nodes:
                        raise ValueError("cyclic or incomplete hierarchy")
                    seen.add(current)
                    parent = nodes[current].parent_id
                    if (current,parent) not in observed:
                        raise ValueError("missing hierarchy edge")
                    current = parent
        return self


class Source(CamelModel):
    """출처(근거 조항)."""

    title: Text
    reference: Text  # 조항 (예: 제8조 제1항)
    url: OptText = None
    law_text: OptText = None  # 근거 법령 조문 원문
    notice_no: OptText = None  # 고시 발령번호. 법률·시행령이면 null
    effective_date: OptText = None  # 시행일 YYYY-MM-DD
    conditions: list[Text] = Field(default_factory=list)
    document_id: OptText = None
    chunk_id: OptText = None
    evidence_id: OptText = None
    source_page: Annotated[int, Field(ge=1, strict=True)] | None = None
    source_span: OptText = None
    document_version: OptText = None
    hierarchy: EvidenceHierarchy | None = None

    @model_validator(mode="after")
    def _hierarchy_source(self):
        if self.hierarchy and (self.hierarchy.document_id != self.document_id
                               or self.hierarchy.target_chunk_id != self.chunk_id):
            raise ValueError("hierarchy must describe its source")
        return self


class ReferenceCase(CamelModel):
    """참고 사례."""

    title: Text
    summary: Text
    case_ref: OptText = None
    case_date: OptText = None
    url: OptText = None


class EvidencePathStep(CamelModel):
    kind: Literal["SEARCH", "CHUNK", "RELATION", "VIOLATION_TYPE"]
    id: Text
    label: Text
    from_id: OptText = None
    to_id: OptText = None
    direction: Literal["OUTGOING", "INCOMING"] | None = None
    node_type: Literal["LEGAL_PROVISION", "VIOLATION_TYPE", "CHUNK"] | None = None
    code: OptText = None
    rule_version: OptText = None


class EvidencePath(CamelModel):
    origin_chunk_id: Text
    target_chunk_id: Text
    steps: Annotated[list[EvidencePathStep], Field(min_length=2, max_length=12)]

    @model_validator(mode="after")
    def _edge_endpoints(self):
        for i, step in enumerate(self.steps):
            if not any((step.from_id, step.to_id, step.direction)):
                continue  # old reports have no explicit edge metadata
            if (step.kind != "RELATION" or not all((step.from_id,step.to_id,step.direction))
                    or i == 0 or i == len(self.steps)-1):
                raise ValueError("invalid traversal edge")
            before, after = self.steps[i-1], self.steps[i+1]
            expected = (before.id,after.id) if step.direction == "OUTGOING" else (after.id,before.id)
            if (before.kind not in ("CHUNK","VIOLATION_TYPE") or after.kind not in ("CHUNK","VIOLATION_TYPE")
                    or (step.from_id,step.to_id) != expected):
                raise ValueError("traversal edge endpoints do not match adjacent nodes")
        return self


def _blank_to_none(value):
    """화면 표시용 이름은 비어 있으면 없는 것으로 본다. 이름 때문에 탈락 기록 전체가 버려지지 않게 한다."""
    if isinstance(value, str):
        return value.strip() or None
    return value


# 탈락 후보의 문서 이름·위치 (Agent src/retrieval/candidate_audit.py의 title·label). 없으면 응답에서 뺀다
CandidateName = Annotated[str | None, BeforeValidator(_blank_to_none)]
_CANDIDATE_NAME_FIELDS = ("title", "label")


def _drop_empty_names(payload: dict) -> dict:
    for candidate in payload.get("rejectedCandidates") or []:
        for key in _CANDIDATE_NAME_FIELDS:
            if candidate.get(key) is None:
                candidate.pop(key, None)
    return payload


class RejectedCandidate(CamelModel):
    chunk_id: Text
    target: Literal["LEGAL_PROVISION", "REFERENCE_CASE"]
    stage: Literal["LEGAL_GUARD", "NARROWING", "FINAL_SELECTION", "GRAPH_EXPANSION", "SOURCE_VERIFICATION"]
    reason_code: Literal["R012_CONDITION_NOT_MET", "PRODUCT_CONFLICT", "JUDGMENT_NARROWING",
        "SELECTION_NOT_RETAINED", "DUPLICATE", "CHUNK_NOT_FOUND", "ORIGIN_NOT_SELECTED",
        "OUT_OF_SCOPE", "CHUNK_TYPE_FILTERED", "DATE_POLICY_EXCLUDED", "SOURCE_UNVERIFIABLE", "GRAPH_CANDIDATE_ERROR"]
    source: Literal["original", "judgment", "graph"]
    request_id: OptText = None
    rank: Annotated[int, Field(ge=1, strict=True)] | None = None
    score: Annotated[float, Field(allow_inf_nan=False)] | None = None
    score_type: Literal["RETRIEVAL", "RRF", "INHERITED", "NOT_SCORED"]
    origin_chunk_id: OptText = None
    returned: bool = False
    title: CandidateName = None  # 문서 이름
    label: CandidateName = None  # 조문·쪽 위치

    @model_validator(mode="after")
    def _score_kind(self):
        if (self.score is None) != (self.score_type == "NOT_SCORED"):
            raise ValueError("candidate score type does not match score")
        return self


class CandidateAudit(CamelModel):
    rejected_candidates: Annotated[list[RejectedCandidate], Field(max_length=500)] = Field(default_factory=list)
    total_rejected: Annotated[int, Field(ge=0)] = 0
    truncated: bool = False
    reason_counts: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    coverage: Literal["RETRIEVED_AND_GRAPH_CANDIDATES"] = "RETRIEVED_AND_GRAPH_CANDIDATES"

    @model_validator(mode="after")
    def _counts(self):
        if (self.total_rejected < len(self.rejected_candidates) or sum(self.reason_counts.values()) != self.total_rejected
                or (not self.truncated and self.total_rejected != len(self.rejected_candidates))):
            raise ValueError("candidate audit counts do not match")
        return self


class Finding(CamelModel):
    """문장별 결과."""

    sentence_id: Text
    text: Text  # 판정한 문장. 재심의 보고서에서는 AI 추천 문구
    decision: Decision
    rationale: Text  # 판단 근거
    violation_code: OptText = None  # 부적합 문장은 부록 D 코드 필수, 적합 문장은 null (completion.py에서 검사)
    sources: list[Source]  # 없으면 []. 부적합 문장은 1개 이상
    reference_cases: list[ReferenceCase]  # 없으면 []
    alternative_text: OptText = None  # 대안 문구 예시
    evidence_paths: list[EvidencePath] = Field(default_factory=list)
    candidate_audit: CandidateAudit | None = None

    @field_validator("candidate_audit",mode="plain")
    @classmethod
    def _optional_audit(cls,value):
        if value is None:
            return None
        try:
            raw = value.model_dump(by_alias=True,mode="json") if isinstance(value,CandidateAudit) else value
            audit = CandidateAudit.model_validate(raw)
            json.dumps(audit.model_dump(by_alias=True,mode="json"),allow_nan=False)
            return audit
        except Exception as exc:
            _audit_failure("validation",exc)
            return None

    @field_serializer("candidate_audit")
    def _serialize_optional_audit(self,value):
        try:
            audit = self._optional_audit(value)
            if audit is None:
                return None
            payload = _drop_empty_names(audit.model_dump(by_alias=True,mode="json"))
            json.dumps(payload,allow_nan=False)
            return payload
        except Exception as exc:
            _audit_failure("serialization",exc)
            return None

    @model_validator(mode="after")
    def _cited_paths(self):
        cited = {s.chunk_id for s in self.sources if s.chunk_id}
        for path in self.evidence_paths:
            chunks = [s.id for s in path.steps if s.kind == "CHUNK"]
            if (path.target_chunk_id not in cited or not chunks
                    or chunks[0] != path.origin_chunk_id or chunks[-1] != path.target_chunk_id):
                raise ValueError("evidence path must connect its origin to a cited source")
        return self


class LegalCheckFlag(CamelModel):
    """"법무 검토 필요" 표시 이유 1건. Agent 판정 일관성 점검(review_checks.py)의 표시와 같은 모양."""

    rule: Text  # 예: CODE_NOT_IN_CITED_LAW. 규칙은 늘어날 수 있어 값은 제한하지 않는다
    message: Text  # 법무팀이 읽을 문장
    evidence_ids: list[Text] = Field(default_factory=list)


class ReportBody(CamelModel):
    """Agent가 보내는 보고서. 검토 사본이 원문과 다를 때 reviewedText를 받는다."""

    decision: Decision
    summary: Text
    reviewed_text: OptText = None
    improvement_note: OptText = None
    findings: Annotated[list[Finding], Field(min_length=1)]
    legal_check_flags: list[LegalCheckFlag] = Field(default_factory=list)  # 1건 이상이면 "법무 검토 필요" 표시. 판정은 그대로


class SuggestionItem(CamelModel):
    text: Annotated[Text, Field(max_length=RECHECK_TEXT_MAX)]  # 재심의할 수 있는 길이까지만
    reason: Text


class NeededInfo(CamelModel):
    code: NeededInfoCode
    label: Text
    reason: Text


class ExcludedSuggestion(CamelModel):
    reason: Text


class SuggestionBody(CamelModel):
    """RA_SUGGEST 성공 때 report 대신 보내는 추천 결과 (판정 없음). outcome별 필수 항목은 completion.py에서 검사.

    outcome 없이 {text, rationale}만 보내는 예전 형식도 받는다. Agent가 새 형식으로 바뀌면 text·rationale을 지운다.
    """

    outcome: Literal["SUGGESTED", "NEEDS_INFO", "SUGGESTION_UNSAFE"] | None = None
    reason: OptText = None
    items: Annotated[list[SuggestionItem], Field(max_length=3)] = []
    needed_info: list[NeededInfo] = []
    excluded: list[ExcludedSuggestion] = []
    text: Text | None = None  # 예전 형식
    rationale: Text | None = None  # 예전 형식


class GuardrailReply(CamelModel):
    """가드레일이 입력을 막았을 때 suggestion 대신 보내는 안내. 시스템 오류가 아니므로 runStatus는 SUCCEEDED."""

    type: Literal["REJECTED"]
    reason: Literal["PRIVACY", "HARMFUL"]
    message: Text


class RunError(CamelModel):
    code: Annotated[Text, Field(max_length=ERROR_CODE_MAX)]
    message: Text
    retryable: bool


class FactVerification(CamelModel):
    states: list[Literal["DRAFT", "VERIFIED"]] = Field(min_length=1, max_length=3)
    version: str = Field(pattern=r"^[0-9a-f]{64}$")

class Claim(CamelModel):
    """문구가 제품에 대해 한 말 하나와 그것을 확인한 제품 사실의 ID."""

    text: Text
    kind: Text = ""
    span: list[int] | None = None
    target: str = ""
    value: str = ""
    unit: str = ""
    basis: str = ""
    role: str = ""
    evidence: list[Text] = Field(default_factory=list, max_length=20)

class ClauseRest(CamelModel):
    """확인한 절에서 근거가 덮지 못한 자리와, 제품 사실이 아니라고 본 이유. 이유는 설명일 뿐 판정에 쓰지 않는다 (leftover.py)."""

    span: list[int] = Field(min_length=2, max_length=2)
    reason: Text
    quote: Text | None = None  # 근거에 이어서 적힌 말이면 그 근거 문장

class ClauseVerdict(CamelModel):
    """문구의 절 하나를 무엇으로 보았는지와 그 이유. 광고의 적법성 판단이 아니다."""

    span: list[int] = Field(min_length=2, max_length=2)
    verdict: Literal["VERIFIED", "UNVERIFIED", "NOT_A_CLAIM", "UNCLEAR"]
    reason: Text
    rest: list[ClauseRest] = Field(default_factory=list, max_length=200)  # VERIFIED에만 쓴다. 근거와 rest가 절의 모든 글자를 덮어야 한다

class CopyAnalysis(CamelModel):
    """문구 전체를 나눠 본 결과. 빠진 글자가 있으면 일부만 분석한 것이다."""

    version: Text
    clauses: list[ClauseVerdict] = Field(min_length=1, max_length=200)

class ClaimRecord(CamelModel):
    text_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    claims: list[Claim] = Field(default_factory=list, max_length=60)
    analysis: CopyAnalysis | None = None  # 이전 Agent는 보내지 않는다. 없으면 '주장 없음'의 근거가 없다


class RunCompletion(CamelModel):
    """성공이면 report(RA_SUGGEST는 suggestion 또는 reply), 실패면 error만 보낸다."""

    schema_version: Text
    review_id: Text
    run_status: Literal["SUCCEEDED", "FAILED"]
    report: ReportBody | None = None
    suggestion: SuggestionBody | None = None
    reply: GuardrailReply | None = None
    error: RunError | None = None
    verification: FactVerification | None = None
    claim_records: list[ClaimRecord] | None = Field(default=None, max_length=3)
