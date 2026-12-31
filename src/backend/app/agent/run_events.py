"""심의 진행 기록 (실시간 경로 추적). 계약: docs/백엔드/실시간_경로추적_진행기록_계약.md

- Agent → 백엔드: POST /internal/v1/review-runs/{runId}/events  (서비스 인증, 기록 1~50건 묶음)
- 화면 → 백엔드: GET  /api/v1/review-runs/{runId}/events?afterSeq=N  (직원 로그인)
- 화면 → 백엔드: GET  /api/v1/review-runs/{runId}/events/stream?afterSeq=N  (SSE, 같은 기록을 생기는 대로 밀어 줌. 12/31 챗봇 추천 문구 토큰 스트리밍용)

기록은 심의 결과와 따로 간다. 잘못된 기록은 그 건만 빼고 나머지를 저장한다(200, rejected에 seq).
같은 seq를 다시 보내면 처음 것을 유지한다(재전송 안전). 실행 상태와 상관없이 받는다(완료 직후 늦게 도착한 기록).
"""

import json
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as DbSession

from app.core.db import SessionLocal
from app.core.deps import Auth, Staff, get_auth, get_db, verify_agent_token
from app.core.errors import ApiError
from app.core.security import utcnow
from app.core.times import to_kst
from app.models import Review, ReviewRun, ReviewRunEvent
from app.models import Session as LoginSession
from app.reviews.runs import expire_if_timed_out

# Agent(src/retrieval/progress.py)와 같은 값. 바꿀 때는 두 곳을 함께 고친다.
Step = Literal[
    "ACCEPTED",
    "QUERY_EXPANDED", "CANDIDATES_FOUND", "LEGAL_TRACE", "EVIDENCE_SELECTED", "JUDGING", "JUDGED",  # 심의·재심의
    "SUGGEST_ANALYZING", "SUGGEST_WRITING", "SUGGEST_CHECKING",  # 추천(RA_SUGGEST): 위반 표현 확인 → 문구 작성 → 문구 검증
    "SUGGEST_DRAFT",  # 추천 모델이 만드는 중 (몇 개째인지만. 검증 전 문구는 저장하지도 보여 주지도 않는다)
]
Kind = Literal["LOOKING", "FOUND", "HOP", "EXAMINING", "DROPPED", "SELECTED", "VIOLATION_CANDIDATE"]
Status = Literal["STARTED", "DONE", "SKIPPED", "FAILED"]
REASONS = frozenset({
    "LOW_RELEVANCE", "PRODUCT_CATEGORY_MISMATCH", "MISSING_PRODUCT_INFO", "CONDITION_NOT_MET", "NOT_IN_FORCE",
    "DUPLICATE", "OUT_OF_SLOTS", "NOT_RETAINED", "ORIGIN_NOT_SELECTED", "OUT_OF_SCOPE", "SOURCE_UNVERIFIABLE",
    "GRAPH_ERROR", "BEST_MATCH", "GRAPH_LINKED",
})
RELATIONS = frozenset({"REFERENCES", "DEFINED_BY", "PART_OF"})
MAX_SEQ = 300
MAX_DATA_BYTES = 16 * 1024
MAX_DETAIL = 100
MAX_SUGGESTIONS = 3
MAX_DRAFT_CHARS = 1000
CHECK_RESULTS = frozenset({"CHECKING", "PASSED", "EXCLUDED"})
STREAM_POLL_SECONDS = 0.3
STREAM_PING_SECONDS = 15
STREAM_MAX_SECONDS = 240  # 실행 시간 제한(약 180초)보다 길게. 넘으면 닫고 화면이 다시 연결한다
NODE_KINDS = {"LOOKING", "EXAMINING", "DROPPED", "SELECTED", "VIOLATION_CANDIDATE"}

internal_router = APIRouter(dependencies=[Depends(verify_agent_token)])
router = APIRouter()


def _node_ok(node: Any) -> bool:
    return isinstance(node, dict) and isinstance(node.get("chunkId"), str) and bool(node["chunkId"].strip())


def _count_ok(value: Any) -> bool:
    return type(value) is int and 1 <= value <= MAX_SUGGESTIONS


def _suggest_data_ok(step: str, data: dict) -> bool:
    """추천 단계 화면에 그대로 보이는 값: 제외할 표현, 만드는 문구 수, 검증 중인 문구 순서(n/total)."""
    if step == "SUGGEST_ANALYZING":
        found = data.get("expressions")
        return isinstance(found, list) and all(isinstance(x, str) and x.strip() for x in found)
    if step == "SUGGEST_WRITING":
        return _count_ok(data.get("count"))
    if step == "SUGGEST_DRAFT" and "drafts" not in data:
        return _count_ok(data.get("count"))
    if step == "SUGGEST_DRAFT":
        drafts = data.get("drafts")
        return (isinstance(drafts, list) and 1 <= len(drafts) <= MAX_SUGGESTIONS
                and all(isinstance(x, str) and x.strip() and len(x) <= MAX_DRAFT_CHARS for x in drafts))
    counts = _count_ok(data.get("current")) and _count_ok(data.get("total")) and data["current"] <= data["total"]
    if "result" not in data:
        return counts
    # 문구별 검사 진행 (12/31): 결과와, 통과했을 때만 그 문구
    text = data.get("text")
    return (counts and data["result"] in CHECK_RESULTS
            and ("text" not in data or isinstance(text, str) and bool(text.strip()) and len(text) <= MAX_DRAFT_CHARS))


def _verified_only(step: str, data: dict | None, author: bool = True) -> dict | None:
    """검증을 통과하지 않은 추천 문구를 뺀다. 저장할 때와 보여 줄 때 모두 쓴다 (예전 Agent가 보냈거나 이미 저장된 초안 포함).

    추천 기록은 작성자에게만 보이므로(reviews/state.py suggestionHistory) 다른 사람에게는 통과한 문구도 뺀다.
    """
    if data is None:
        return None
    if step == "SUGGEST_DRAFT":
        return {"count": len(data["drafts"])} if isinstance(data.get("drafts"), list) else {k: v for k, v in data.items() if k == "count"}
    if step == "SUGGEST_CHECKING" and not (author and data.get("result") == "PASSED"):
        return {k: v for k, v in data.items() if k in ("current", "total", "result")}
    return data


class RunEventIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    seq: int = Field(ge=1, le=MAX_SEQ)
    step: Step
    kind: Kind | None = None
    status: Status
    occurred_at: AwareDatetime = Field(alias="occurredAt")
    data: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _contract(self):
        if (self.step == "LEGAL_TRACE") != (self.kind is not None):
            raise ValueError("kind는 LEGAL_TRACE에만, LEGAL_TRACE에는 반드시 있어야 합니다")
        data = self.data or {}
        if self.data is not None and len(json.dumps(self.data, ensure_ascii=False).encode("utf-8")) > MAX_DATA_BYTES:
            raise ValueError("data는 16KB 이하여야 합니다")
        if self.kind in NODE_KINDS and not _node_ok(data.get("node")):
            raise ValueError("node.chunkId가 필요합니다")
        if self.kind in ("DROPPED", "SELECTED"):
            if data.get("reason") not in REASONS:
                raise ValueError("reason이 사유 코드 목록에 없습니다")
            detail = data.get("detail")
            if detail is not None and (not isinstance(detail, str) or len(detail) > MAX_DETAIL):
                raise ValueError("detail은 100자 이하 문장이어야 합니다")
        if self.kind == "HOP" and not (_node_ok(data.get("from")) and _node_ok(data.get("to"))
                                       and data.get("relation") in RELATIONS):
            raise ValueError("HOP에는 from·to의 chunkId와 relation이 필요합니다")
        if self.kind == "FOUND" and not all(_node_ok(n) for n in data.get("nodes") or [None]):
            raise ValueError("FOUND에는 nodes[].chunkId가 필요합니다")
        if self.step.startswith("SUGGEST_") and self.data is not None and not _suggest_data_ok(self.step, data):
            raise ValueError("추천 단계의 data가 계약과 다릅니다")
        return self


class RunEventsIn(BaseModel):
    events: list[dict[str, Any]] = Field(min_length=1, max_length=50)


def event_view(event: ReviewRunEvent, author: bool = False) -> dict:
    view = {"seq": event.seq, "step": event.step}
    if event.kind is not None:
        view["kind"] = event.kind
    view |= {"status": event.status, "occurredAt": to_kst(event.occurred_at)}
    if event.data is not None:
        view["data"] = _verified_only(event.step, event.data, author)
    return view


def is_author(db: DbSession, run: ReviewRun, user) -> bool:
    review = db.get(Review, run.review_id)
    return review is not None and review.author_id == user.id


@internal_router.post(
    "/review-runs/{runId}/events",
    summary="심의 진행 기록 (Agent → 백엔드)",
    description="Authorization: Bearer {AGENT_TOKEN}. 기록 1~50건. 잘못된 기록은 그 건만 빼고 저장(rejected). "
    "같은 seq는 처음 것을 유지(duplicates)",
)
def post_events(runId: str, body: RunEventsIn, db: DbSession = Depends(get_db)):
    if db.get(ReviewRun, runId) is None:
        raise ApiError(404, "NOT_FOUND", "실행을 찾을 수 없습니다.")
    rows, rejected = [], []
    now = utcnow()
    for raw in body.events:
        try:
            event = RunEventIn.model_validate(raw)
        except ValidationError as exc:
            seq = raw.get("seq") if isinstance(raw.get("seq"), int) else None
            fields = sorted({".".join(str(p) for p in err["loc"]) or "event" for err in exc.errors()})
            rejected.append({"seq": seq, "code": "INVALID", "fields": fields})
            continue
        rows.append({"run_id": runId, "seq": event.seq, "step": event.step, "kind": event.kind,
                     "status": event.status, "occurred_at": event.occurred_at, "data": _verified_only(event.step, event.data),
                     "received_at": now})
    stored = 0
    if rows:
        result = db.execute(insert(ReviewRunEvent).values(rows).on_conflict_do_nothing(index_elements=["run_id", "seq"]))
        stored = result.rowcount or 0
    db.commit()
    return {"stored": stored, "duplicates": len(rows) - stored, "rejected": rejected}


@router.get(
    "/review-runs/{runId}/events",
    summary="심의 진행 기록 조회 (실시간 경로 추적)",
    description="seq 순서. afterSeq보다 큰 기록만 준다. 실행이 QUEUED·RUNNING이면 실행 상태 조회와 같은 간격으로 다시 조회",
)
def get_events(runId: str, user: Staff, afterSeq: int = Query(0, ge=0), db: DbSession = Depends(get_db)):
    run = db.get(ReviewRun, runId)
    if run is None:
        raise ApiError(404, "NOT_FOUND", "실행을 찾을 수 없습니다.")
    if expire_if_timed_out(db, run):  # 이 API만 조회하는 화면도 시간 초과를 알 수 있게 한다
        db.commit()
    events = db.scalars(
        select(ReviewRunEvent).where(ReviewRunEvent.run_id == runId, ReviewRunEvent.seq > afterSeq)
        .order_by(ReviewRunEvent.seq)
    ).all()
    author = is_author(db, run, user)
    items = [event_view(e, author) for e in events]
    return {"runId": runId, "runStatus": run.status, "items": items,
            "lastSeq": items[-1]["seq"] if items else afterSeq}



def _sse(event: str, data: dict, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(jsonable_encoder(data), ensure_ascii=False)}\n\n"


@router.get(
    "/review-runs/{runId}/events/stream",
    summary="심의 진행 기록 실시간 수신 (SSE)",
    description="text/event-stream. 기록이 생기면 `event: progress`로 한 건씩(id=seq), 실행이 끝나면 `event: end`(runStatus, lastSeq)를 "
    "보내고 닫는다. 15초마다 빈 줄(ping). 다시 연결할 때는 Last-Event-ID 또는 afterSeq부터 이어 준다",
)
def stream_events(runId: str, user: Staff, afterSeq: int = Query(0, ge=0),
                  last_event_id: str | None = Header(None, alias="Last-Event-ID"), auth: Auth = Depends(get_auth), db: DbSession = Depends(get_db)):
    opened = db.get(ReviewRun, runId)
    if opened is None:
        raise ApiError(404, "NOT_FOUND", "실행을 찾을 수 없습니다.")
    author = is_author(db, opened, user)
    login = auth.session.token_hash
    start = max(afterSeq, int(last_event_id) if last_event_id and last_event_id.isdigit() else 0)

    def events():
        last, began, pinged = start, time.monotonic(), time.monotonic()
        yield "retry: 3000\n\n"
        while True:
            # 연결 동안 DB 연결을 붙잡지 않게 조회마다 새로 연다
            with SessionLocal() as session:
                if session.scalar(select(LoginSession.token_hash).where(LoginSession.token_hash == login)) is None:
                    return      # 연결 중에 로그아웃·역할 변경·정지된 사용자에게는 더 보내지 않는다
                run = session.get(ReviewRun, runId)
                if run is not None and expire_if_timed_out(session, run):
                    session.commit()
                status = run.status if run is not None else "FAILED"
                rows = session.scalars(
                    select(ReviewRunEvent).where(ReviewRunEvent.run_id == runId, ReviewRunEvent.seq > last)
                    .order_by(ReviewRunEvent.seq)
                ).all()
                views = [event_view(row, author) for row in rows]
            for view in views:
                last = view["seq"]
                yield _sse("progress", view, last)
            if status not in ("QUEUED", "RUNNING"):
                yield _sse("end", {"runStatus": status, "lastSeq": last})
                return
            now = time.monotonic()
            if now - began > STREAM_MAX_SECONDS:
                return
            if now - pinged >= STREAM_PING_SECONDS:
                pinged = now
                yield ": ping\n\n"
            time.sleep(STREAM_POLL_SECONDS)

    # X-Accel-Buffering: Nginx가 모았다가 보내지 않게. no-transform: 중간에서 압축하지 않게
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
