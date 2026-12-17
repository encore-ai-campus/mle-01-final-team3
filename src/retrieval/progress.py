"""실시간 경로 추적 진행 기록 (docs/백엔드/실시간_경로추적_진행기록_계약.md).

검색기는 기록을 on_progress(event) 콜백으로 내보내기만 한다. 순번(seq)·runId·전송·재시도는 워커가 맡는다.
기록을 만들거나 내보내다 실패해도 검색은 그대로 계속한다 (계약 규칙 1). 원문은 넣지 않고 chunkId만 쓴다 (규칙 4).
"""
import json
import logging
import math
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import wraps

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))

STEPS = ("ACCEPTED", "QUERY_EXPANDED", "CANDIDATES_FOUND", "LEGAL_TRACE", "EVIDENCE_SELECTED", "JUDGING", "JUDGED")
TRACE_KINDS = ("LOOKING", "FOUND", "HOP", "EXAMINING", "DROPPED", "SELECTED", "VIOLATION_CANDIDATE")
STATUSES = ("STARTED", "DONE", "SKIPPED", "FAILED")
RELATIONS = ("REFERENCES", "DEFINED_BY", "PART_OF")
CANDIDATE_KINDS = {"LEGAL_PROVISION": "LAW", "REFERENCE_CASE": "CASE", "PRODUCT_FACT": "FACT"}

# 사유 코드 → 화면 문구. v0.1 9개 + 현재 검색기가 실제로 쓰는 기준 5개(계약 '정할 것 2'에 따라 추가).
REASONS = {
    "LOW_RELEVANCE": "광고 문구와 관련이 적음",
    "PRODUCT_CATEGORY_MISMATCH": "제품 분류와 맞지 않음",
    "MISSING_PRODUCT_INFO": "판단에 필요한 제품 정보가 없음",  # 현재 검색기는 내보내지 않음
    "CONDITION_NOT_MET": "조항의 적용 조건에 해당하지 않음",
    "NOT_IN_FORCE": "기준일에 시행 중이 아님",
    "DUPLICATE": "같은 내용의 근거가 이미 있음",
    "OUT_OF_SLOTS": "근거 개수 한도를 넘음",  # 현재 검색기는 내보내지 않음 (NOT_RETAINED 참고)
    "NOT_RETAINED": "최종 근거 목록에 남지 않음",
    "ORIGIN_NOT_SELECTED": "연결된 출발 조항이 근거로 뽑히지 않음",
    "OUT_OF_SCOPE": "검색 범위에 해당하지 않음",
    "SOURCE_UNVERIFIABLE": "원문을 확인할 수 없음",
    "GRAPH_ERROR": "그래프 후보를 처리하지 못함",
    "BEST_MATCH": "광고 문구와 가장 잘 맞음",
    "GRAPH_LINKED": "그래프로 연결된 조항",
}
SELECT_REASONS = ("BEST_MATCH", "GRAPH_LINKED")

# 탈락 기록(candidate_audit) 사유 → 진행 기록 사유.
# SELECTION_NOT_RETAINED는 예약·예외 보존·개수 한도 중 무엇 때문인지 확인하지 않으므로 OUT_OF_SLOTS로 단정하지 않는다.
AUDIT_REASONS = {
    "R012_CONDITION_NOT_MET": "CONDITION_NOT_MET",
    "PRODUCT_CONFLICT": "PRODUCT_CATEGORY_MISMATCH",
    "JUDGMENT_NARROWING": "LOW_RELEVANCE",  # 검색어별 상위 후보만 남기는 단계: 순위가 낮아 빠짐
    "SELECTION_NOT_RETAINED": "NOT_RETAINED",
    "DUPLICATE": "DUPLICATE",
    "DATE_POLICY_EXCLUDED": "NOT_IN_FORCE",
    "ORIGIN_NOT_SELECTED": "ORIGIN_NOT_SELECTED",
    "OUT_OF_SCOPE": "OUT_OF_SCOPE",
    "CHUNK_TYPE_FILTERED": "OUT_OF_SCOPE",
    "CHUNK_NOT_FOUND": "SOURCE_UNVERIFIABLE",
    "SOURCE_UNVERIFIABLE": "SOURCE_UNVERIFIABLE",
    "GRAPH_CANDIDATE_ERROR": "GRAPH_ERROR",
}

MAX_EVENTS = 300
MAX_CANDIDATES = 30
MAX_DATA_BYTES = 16 * 1024
MAX_DETAIL = 100
MAX_QUERY_TEXT = 200
MAX_MINOR_EVENTS = 100  # 검색 한 번의 LOOKING·EXAMINING 합계. 300건 한도 안에서 판정 기록 자리를 남긴다

OnProgress = Callable[[dict], None]


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="milliseconds")


def make_event(step: str, status: str = "DONE", *, kind: str | None = None, data: dict | None = None) -> dict:
    event = {"step": step}
    if kind is not None:
        event["kind"] = kind
    event |= {"status": status, "occurredAt": now_iso()}
    if data is not None:
        event["data"] = data
    return event


def data_size(data) -> int:
    return len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8"))


def fit_data(data: dict | None) -> dict | None:
    """16KB를 넘으면 목록 필드를 반씩 줄인다. 그래도 넘으면 None(기록을 보내지 않음)."""
    if data is None or data_size(data) <= MAX_DATA_BYTES:
        return data
    data = dict(data)
    lists = [key for key, value in data.items() if isinstance(value, list)]
    while lists and data_size(data) > MAX_DATA_BYTES:
        longest = max(lists, key=lambda key: len(data[key]))
        if len(data[longest]) <= 1:
            break
        data[longest] = data[longest][: len(data[longest]) // 2]
    return data if data_size(data) <= MAX_DATA_BYTES else None


def _quiet(function):
    """진행 기록 쪽 오류는 로그만 남기고 삼킨다. 검색·판정으로 번지지 않는다."""
    @wraps(function)
    def guarded(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 계약 규칙 1
            try:
                logger.warning("progress event skipped operation=%s error_type=%s",
                               function.__qualname__, type(exc).__name__)
            except Exception:  # noqa: BLE001
                pass
            return None
    return guarded


def _score(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


class ProgressReporter:
    """검색 요청 한 건의 진행 기록을 on_progress로 내보낸다. on_progress가 없으면 아무것도 하지 않는다.

    describe(chunk_id) → {chunkId, label, title}. 화면 표시용 이름이고, 계층은 워커·화면이 chunkId로 채운다.
    """

    def __init__(self, on_progress: OnProgress | None = None):
        self._send = on_progress
        self.describe: Callable[[str], dict] = lambda chunk_id: {"chunkId": chunk_id}
        self.shown: set[str] = set()      # CANDIDATES_FOUND로 화면에 보인 후보
        self.linked: set[str] = set()     # 그래프로 건너가 붙은 조항 (HOP)
        self._dropped: set[str] = set()   # 이미 DROPPED를 보낸 후보 (후보당 한 번)
        self._looked: set[str] = set()    # 이미 LOOKING을 보낸 출발 조항
        self._examined: set[str] = set()  # 이미 EXAMINING을 보낸 후보
        self._minor = 0

    @property
    def enabled(self) -> bool:
        return self._send is not None

    @_quiet
    def emit(self, step, status="DONE", *, kind=None, data=None):
        if self._send is None:
            return
        fitted = fit_data(data)
        if data is not None and fitted is None:
            logger.warning("progress event too large step=%s kind=%s", step, kind)
            return
        self._send(make_event(step, status, kind=kind, data=fitted))

    def node(self, chunk_id: str) -> dict:
        try:
            described = self.describe(chunk_id)
        except Exception:  # noqa: BLE001 - 표시 이름을 못 만들어도 chunkId만 있으면 된다
            described = None
        node = {"chunkId": chunk_id}
        if isinstance(described, dict):
            node |= {key: described[key] for key in ("label", "title") if isinstance(described.get(key), str)
                     and described[key].strip()}
        return node

    def candidate(self, chunk_id, target, score=None, rule=None) -> dict:
        node = self.node(chunk_id)
        item = {"chunkId": chunk_id, "kind": CANDIDATE_KINDS.get(target, "FACT")}
        if "label" in node:
            item["label"] = node["label"]
        item["score"] = _score(score)
        if rule is not None:
            item["rule"] = rule
        return item

    @_quiet
    def queries(self, original: str, expansions):
        if not self.enabled:
            return
        queries = [{"rule": "original", "text": original[:MAX_QUERY_TEXT]}]
        queries += [{"rule": q.rule, "text": q.text[:MAX_QUERY_TEXT]} for q in expansions]
        self.emit("QUERY_EXPANDED", data={"queries": queries})

    @_quiet
    def found(self, target: str, method: str, hits, judgment=(), rankings=None):
        """검색 후보: 전체 범위 검색 순서대로, 다음에 판정 행 후보. 최대 30개."""
        if not self.enabled:
            return
        best_rule = {}
        for rule, ranking in (rankings or {}).items():
            for position, hit in enumerate(ranking):
                if hit.chunk_id not in best_rule or position < best_rule[hit.chunk_id][0]:
                    best_rule[hit.chunk_id] = (position, rule)
        items, seen = [], set()
        for hit, default_rule in [*((h, "original") for h in hits), *((h, "judgment") for h in judgment)]:
            if hit.chunk_id in seen:
                continue
            seen.add(hit.chunk_id)
            rule = default_rule if default_rule == "original" else best_rule.get(hit.chunk_id, (0, "judgment"))[1]
            items.append(self.candidate(hit.chunk_id, target, hit.score, rule))
            if len(items) >= MAX_CANDIDATES:
                break
        self.shown.update(item["chunkId"] for item in items)
        self.emit("CANDIDATES_FOUND", data={"target": CANDIDATE_KINDS.get(target), "method": method,
                                            "candidates": items})

    @_quiet
    def dropped(self, rejected, detail: str | None = None):
        """candidate_audit 기록 한 건 → LEGAL_TRACE DROPPED. 화면에 보인 후보와 그래프 제안만, 후보당 한 번."""
        if not self.enabled or rejected.chunkId in self._dropped:
            return
        if rejected.chunkId not in self.shown and rejected.source != "graph":
            return
        self._dropped.add(rejected.chunkId)
        if detail is None and rejected.source == "graph" and rejected.originChunkId:
            origin = self.node(rejected.originChunkId)
            detail = f"{origin.get('label') or origin['chunkId']}에서 그래프로 연결된 후보"
        if detail is None and rejected.reasonCode == "PRODUCT_CONFLICT":
            detail = "건강기능식품 건인데 '건강기능식품이 아닌 것' 조항만 가리킴"
        self.trace("DROPPED", rejected.chunkId, AUDIT_REASONS.get(rejected.reasonCode, "NOT_RETAINED"), detail)

    def _minor_budget(self) -> bool:
        if self._minor >= MAX_MINOR_EVENTS:
            return False
        self._minor += 1
        return True

    @_quiet
    def looking(self, chunk_id: str):
        """이 조항에서 그래프로 연결된 조항을 찾는 중 (짝 조항·인용 조항 조회). 출발 조항당 한 번."""
        if not self.enabled or chunk_id in self._looked or not self._minor_budget():
            return
        self._looked.add(chunk_id)
        self.trace("LOOKING", chunk_id)

    @_quiet
    def examining(self, chunk_id: str, graph: bool = False):
        """후보를 적용 조건·제품 분류·시행일 같은 규칙으로 검사하는 중. 화면에 보인 후보와 그래프 후보만, 후보당 한 번."""
        if (not self.enabled or chunk_id in self._examined or (chunk_id not in self.shown and not graph)
                or not self._minor_budget()):
            return
        self._examined.add(chunk_id)
        self.trace("EXAMINING", chunk_id)

    @_quiet
    def trace(self, kind: str, chunk_id: str, reason: str | None = None, detail: str | None = None):
        data = {"node": self.node(chunk_id)}
        if reason is not None:
            data["reason"] = reason
        if detail:
            data["detail"] = detail[:MAX_DETAIL]
        self.emit("LEGAL_TRACE", kind=kind, data=data)

    @_quiet
    def hop(self, origin_id: str, relation: str, target_id: str):
        self.linked.add(target_id)
        self.emit("LEGAL_TRACE", kind="HOP", data={"from": self.node(origin_id), "relation": relation,
                                                    "to": self.node(target_id)})

    @_quiet
    def selected(self, evidence):
        """최종 근거 한 건 → LEGAL_TRACE SELECTED (법령·사례)."""
        chunk_id = evidence.chunkId
        self.trace("SELECTED", chunk_id, "GRAPH_LINKED" if chunk_id in self.linked else "BEST_MATCH")

    @_quiet
    def finished(self, results):
        if not self.enabled:
            return
        items = []
        for item in results[:MAX_CANDIDATES]:
            score = getattr(getattr(item, "score", None), "retrieval", None)
            rule = "graph" if item.chunkId in self.linked else None
            items.append(self.candidate(item.chunkId, item.evidenceType, score, rule))
        self.emit("EVIDENCE_SELECTED", data={"selected": items})
