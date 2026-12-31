"""백엔드 작업 요청 모델과 Agent 실행 큐.

큐는 PostgreSQL에 둔다. 백엔드 DB와 섞지 않도록 Agent 전용 DB·계정(AGENT_DATABASE_URL)을 쓰고,
테이블(review_jobs)도 Agent가 직접 만든다 (백엔드 Alembic 마이그레이션에 넣지 않는다).

시각 칸(accepted_at·completed_at)과 입력 지문(input_sha256)은 나중에 붙였다. 이미 있는 표에는 ALTER TABLE로 더하고,
그 전에 들어온 행의 accepted_at은 칸을 더한 시각, completed_at·input_sha256은 비어 있다.
"""

import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal, cast, get_args
from urllib.parse import urlsplit

import psycopg2
from psycopg2.extensions import cursor as Cursor
from psycopg2.extras import Json
from psycopg2 import sql
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel


Text = Annotated[str, StringConstraints(pattern=r"\S")]
JobStatus = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]
CompletedStatus = Literal["SUCCEEDED", "FAILED"]
COMPLETED_STATUSES = ("SUCCEEDED", "FAILED")
PING_AFTER_SECONDS = 1  # 이만큼 쉰 연결은 쓰기 전에 살아 있는지 확인한다 (SSH 터널이 끊겼을 수 있다)


def job_database_url() -> str:
    url = os.environ.get("AGENT_DATABASE_URL", "")
    if not url:
        raise RuntimeError("AGENT_DATABASE_URL이 필요합니다. 백엔드 DB와 다른 Agent 전용 DB를 지정하세요.")
    check_same_db_server(os.environ.get("DATABASE_URL", ""), url)
    return url


def _db_server(url: str) -> tuple[str, int]:
    """DB 주소에서 서버(호스트, 포트)만 꺼낸다. 호스트가 없으면 이 PC로 본다."""
    parts = urlsplit(url)
    host = (parts.hostname or "localhost").lower()
    if host in ("127.0.0.1", "::1"):
        host = "localhost"
    return host, parts.port or 5432


def check_same_db_server(backend_url: str, agent_url: str) -> None:
    """백엔드 DB와 Agent DB가 다른 서버에 있으면 시작하지 않는다.

    runId는 백엔드 DB가 run_001부터 순번으로 뽑고, Agent DB는 그 runId를 겹치지 않는 번호로 믿고 쓴다.
    로컬 백엔드 DB와 공유 Agent DB를 섞어 쓰면 다른 사람의 같은 번호와 겹쳐 접수가 거절된다 (12/7 run_003).
    DATABASE_URL이 없는 환경(Agent만 따로 띄운 경우)에서는 검사하지 않는다.
    """
    if not backend_url:
        return
    backend, agent = _db_server(backend_url), _db_server(agent_url)
    if backend != agent:
        raise RuntimeError(
            "백엔드 DB와 Agent DB가 다른 서버를 가리킵니다 "
            f"(DATABASE_URL={backend[0]}:{backend[1]}, AGENT_DATABASE_URL={agent[0]}:{agent[1]}). "
            "둘 다 공유 DB 또는 둘 다 내 PC DB로 맞추세요. 섞어 쓰면 runId가 다른 사람의 것과 겹쳐 접수가 거절됩니다."
        )


class AttachmentReference(BaseModel):
    attachment_id: Text = Field(alias="attachmentId")
    filename: Text
    url: Text


class InvalidJobInput(ValueError):
    """접수 검증을 통과할 수 없는 작업 본문. 저장해 둔 작업이면 worker가 실패로 알린다. payload는 그 본문."""

    reason = "작업 입력 형식이 올바르지 않습니다."

    def __init__(self, payload: dict):
        super().__init__(self.reason)  # 입력 값은 메시지에 넣지 않는다
        self.payload = payload


class ProductInfoConflict(InvalidJobInput):
    """두 제품 정보 필드 값이 다르다."""

    reason = "additionalProductInfo와 additional_product_info의 값이 다릅니다."


class EmphasisPointsInvalid(InvalidJobInput):
    """강조 항목이 허용값이 아니거나 두 표기의 값이 다르다."""

    reason = "emphasisPoints가 허용된 강조 항목이 아닙니다."


# 백엔드 SuggestRequest(src/backend/app/reviews/schemas.py Emphasis)와 같은 값. Agent 이미지에는 백엔드 코드가 없어 따로 둔다
Emphasis = Literal["원재료", "맛", "섭취 편의", "제조 방식", "제품 특징", "인정 기능성"]
APPROVED_FUNCTION_EMPHASIS = "인정 기능성"  # 건강기능식품만


def unify_product_info(data: dict) -> dict:
    """추가 제품 정보를 additionalProductInfo 하나로 모은다. 두 이름의 값이 다르면 고르지 않고 거절한다.

    가드레일이 검사한 값과 모델에 보내는 값이 달라지지 않게, 접수·저장 작업 재사용·어댑터가 모두 이 함수를 거친다.
    """
    if "additional_product_info" not in data:
        return data
    data = dict(data)
    snake = data.pop("additional_product_info")
    camel = data.get("additionalProductInfo")
    if snake is not None and camel is not None and snake != camel:
        raise ProductInfoConflict(data)
    data["additionalProductInfo"] = snake if camel is None else camel
    return data


def unify_emphasis_points(data: dict) -> dict:
    """강조 항목을 emphasisPoints 하나로 모으고 허용값만 받는다. 모델에는 여기를 지난 값만 간다."""
    if "emphasis_points" not in data and "emphasisPoints" not in data:
        return data
    data = dict(data)
    snake, camel = data.pop("emphasis_points", None), data.get("emphasisPoints")
    if snake is not None and camel is not None and snake != camel:
        raise EmphasisPointsInvalid(data)
    points = snake if camel is None else camel
    if points is not None:
        if not isinstance(points, list) or any(point not in get_args(Emphasis) for point in points):
            raise EmphasisPointsInvalid(data)
        category = data.get("productCategory", data.get("product_category"))
        if APPROVED_FUNCTION_EMPHASIS in points and category != "HEALTH_FUNCTIONAL_FOOD":
            raise EmphasisPointsInvalid(data)
        points = list(dict.fromkeys(points))
    data["emphasisPoints"] = points
    return data


def normalize_job_input(data: dict) -> dict:
    """접수·저장 작업 재사용·어댑터가 함께 거치는 정규화와 검증."""
    return unify_emphasis_points(unify_product_info(data))


class ReviewJob(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="allow")

    @model_validator(mode="before")
    @classmethod
    def _normalized(cls, data):
        return normalize_job_input(data) if isinstance(data, dict) else data

    schema_version: Literal["1.0"]
    run_id: Text
    review_id: Text
    stage: Literal["AI_SCREENING", "RA_SUGGEST", "RA_RECHECK"]
    title: Text
    product_category: Literal["HEALTH_FUNCTIONAL_FOOD", "GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"]
    channel: Literal["DETAIL_PAGE", "SNS", "BANNER"]
    main_ingredients: list[Text] = Field(default_factory=list)
    recognition_no: Text | None = None  # 기능성원료 인정번호(YYYY-N, 건강기능식품만). 백엔드가 보내며, 있으면 검색기가 개별인정형 상품 사실을 조회한다.
    text: Text
    attachments: list[AttachmentReference] = Field(default_factory=list)
    base_report_run_id: Text | None = None
    base_report: dict[str, Any] | None = None
    initial_report: dict[str, Any] | None = None
    legal_opinion: Text | None = None
    # 추천 작업의 추가 제품 정보 (camelCase additionalProductInfo). 없으면 저장·전달 형식에 넣지 않는다
    additional_product_info: dict[str, str] | None = Field(default=None, exclude_if=lambda value: value is None)
    # 추천 작업의 강조 항목 (camelCase emphasisPoints). 없으면 저장·전달 형식에 넣지 않는다
    emphasis_points: list[Emphasis] | None = Field(default=None, exclude_if=lambda value: value is None)


class RunIdConflict(Exception):
    """이미 접수한 runId를 다른 검토 건 또는 단계에 재사용했다."""


class ReviewJobStore:
    def __init__(self, url: str, *, queue_schema: str | None = None) -> None:
        # 백엔드 .env처럼 SQLAlchemy 형식(postgresql+psycopg2://)으로 적어도 받는다
        self.dsn = url.replace("postgresql+psycopg2://", "postgresql://", 1)
        self.queue_schema = queue_schema if queue_schema is not None else os.environ.get("AGENT_QUEUE_SCHEMA", "public")
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", self.queue_schema):
            raise ValueError("Invalid agent queue schema")
        self._lock = threading.Lock()  # 접수 서버는 여러 스레드가 같은 store를 쓴다
        self._conn = None
        self._used_at = 0.0
        with self._statement() as cur:
            # 접수 서버와 워커가 동시에 떠도 테이블은 한 번만 만든다.
            # 한 번에 보낸 문장들은 PostgreSQL이 트랜잭션 하나로 묶으므로 잠금이 끝까지 유지된다
            cur.execute("""
                SELECT pg_advisory_xact_lock(hashtext('agent.review_jobs'));
                CREATE TABLE IF NOT EXISTS review_jobs (
                    seq bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
                    run_id text PRIMARY KEY,
                    review_id text NOT NULL,
                    stage text NOT NULL,
                    status text NOT NULL CHECK (status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')),
                    payload jsonb
                );
                ALTER TABLE review_jobs
                    ADD COLUMN IF NOT EXISTS accepted_at timestamptz NOT NULL DEFAULT now(),
                    ADD COLUMN IF NOT EXISTS completed_at timestamptz,
                    ADD COLUMN IF NOT EXISTS input_sha256 text
            """)

    @contextmanager
    def _tx(self) -> Iterator[Cursor]:
        """여러 문장을 트랜잭션 하나로 실행한다. 정상 종료면 commit, 오류면 rollback. 연결은 닫지 않고 다시 쓴다."""
        with self._connection() as conn:
            conn.autocommit = False
            with conn, conn.cursor() as cur:
                yield cur

    @contextmanager
    def _statement(self) -> Iterator[Cursor]:
        """문장 하나만 실행한다. 바로 확정되므로 트랜잭션 시작·확정을 따로 보내지 않아 DB 왕복이 1번이다."""
        with self._connection() as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                yield cur

    @contextmanager
    def _connection(self):
        """연결 하나를 계속 쓴다. 공유 DB가 멀어 새로 연결하는 데만 1초쯤 걸린다. 끊겼으면 버리고 다시 연결한다."""
        with self._lock:
            if self._conn is not None and time.monotonic() - self._used_at > PING_AFTER_SECONDS:
                try:
                    self._conn.autocommit = True
                    with self._conn.cursor() as cur:
                        cur.execute("SELECT 1")
                except (psycopg2.OperationalError, psycopg2.InterfaceError):
                    self._discard()
            if self._conn is None:
                conn = psycopg2.connect(self.dsn)
                try:
                    conn.autocommit = True
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (self.queue_schema,))
                        if cur.fetchone() is None:
                            raise RuntimeError("Agent queue schema does not exist")
                        cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.queue_schema)))
                    self._conn = conn
                except Exception:
                    conn.close()
                    raise
            try:
                yield self._conn
            except (psycopg2.OperationalError, psycopg2.InterfaceError):
                self._discard()
                raise
            finally:
                self._used_at = time.monotonic()

    def _discard(self) -> None:
        conn, self._conn = self._conn, None
        conn.close()

    def accept(self, job: ReviewJob) -> JobStatus:
        """처음 받은 본문을 한 번 저장하고 현재 상태를 반환한다."""
        with self._tx() as cur:
            cur.execute(
                """
                INSERT INTO review_jobs (run_id, review_id, stage, status, payload, input_sha256)
                VALUES (%s, %s, %s, 'QUEUED', %s, %s) ON CONFLICT (run_id) DO NOTHING
                """,
                (job.run_id, job.review_id, job.stage, Json(job.model_dump(mode="json", by_alias=True)),
                 input_fingerprint(job)),
            )
            cur.execute("SELECT review_id, stage, status FROM review_jobs WHERE run_id = %s", (job.run_id,))
            review_id, stage, status = cur.fetchone()
            if (review_id, stage) != (job.review_id, job.stage):
                raise RunIdConflict
            return cast(JobStatus, status)

    def claim_next(self) -> ReviewJob | None:
        """가장 먼저 접수된 작업을 실행 중으로 전환해 워커 하나에 전달한다. 다른 워커가 잡은 행은 건너뛴다."""
        with self._statement() as cur:
            cur.execute("""
                UPDATE review_jobs SET status = 'RUNNING'
                WHERE run_id = (
                    SELECT run_id FROM review_jobs WHERE status = 'QUEUED'
                    ORDER BY seq LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                RETURNING payload
            """)
            row = cur.fetchone()
            return ReviewJob.model_validate(row[0]) if row is not None else None

    def claim_review(self, run_id: str) -> ReviewJob | None:
        """지정된 작업(심의·재심의·추천 문구 생성)을 한 번만 가져온다."""
        with self._statement() as cur:
            cur.execute("""
                UPDATE review_jobs SET status = 'RUNNING'
                WHERE run_id = %s AND status = 'QUEUED' AND stage IN ('AI_SCREENING', 'RA_SUGGEST', 'RA_RECHECK')
                RETURNING payload
            """, (run_id,))
            row = cur.fetchone()
            if row is None:
                return None
            normalize_job_input(row[0])  # InvalidJobInput을 검증 오류에 묻히지 않게 먼저 던진다
            try:
                return ReviewJob.model_validate(row[0])
            except ValueError as exc:  # 저장한 뒤 계약이 바뀐 작업 등. 실패로 알리지 못하고 RUNNING에 남지 않게 한다 (CP49)
                raise InvalidJobInput(row[0]) from exc

    def queued_stage(self, run_id: str) -> str | None:
        """아직 아무도 가져가지 않은 작업의 단계. 워커가 검색기를 준비할지 정할 때만 쓴다 (상태는 바꾸지 않는다)."""
        with self._statement() as cur:
            cur.execute("SELECT stage FROM review_jobs WHERE run_id = %s AND status = 'QUEUED'", (run_id,))
            row = cur.fetchone()
            return row[0] if row is not None else None

    def next_actionable_run_id(self) -> str | None:
        """가장 오래된 대기 작업 또는 백엔드 통지가 남은 작업의 runId를 읽는다.

        실행 상태 전환은 run_one의 claim_review가 원자적으로 처리한다.
        """
        with self._statement() as cur:
            cur.execute("""
                SELECT run_id FROM review_jobs
                WHERE status = 'QUEUED'
                   OR (status IN ('SUCCEEDED', 'FAILED') AND payload IS NOT NULL)
                ORDER BY seq LIMIT 1
            """)
            row = cur.fetchone()
            return row[0] if row is not None else None

    def next_resend_run_id(self) -> str | None:
        """백엔드 통지가 남은 작업만 읽는다. 검색을 쓸 수 없는 동안에도 저장한 결과는 다시 보낸다."""
        with self._statement() as cur:
            cur.execute("""
                SELECT run_id FROM review_jobs
                WHERE status IN ('SUCCEEDED', 'FAILED') AND payload IS NOT NULL
                ORDER BY seq LIMIT 1
            """)
            row = cur.fetchone()
            return row[0] if row is not None else None

    def mark_completed(self, run_id: str, status: CompletedStatus, completion: dict | None = None) -> bool:
        """완료 상태와 미전송 완료 통지를 함께 기록한다."""
        if status not in COMPLETED_STATUSES:
            raise ValueError("완료 상태는 SUCCEEDED 또는 FAILED여야 합니다.")
        payload = Json(completion) if completion is not None else None
        with self._statement() as cur:
            cur.execute(
                "UPDATE review_jobs SET status = %s, payload = %s, completed_at = now() "
                "WHERE run_id = %s AND status = 'RUNNING'",
                (status, payload, run_id),
            )
            return cur.rowcount == 1

    def pending_completion(self, run_id: str) -> dict | None:
        with self._statement() as cur:
            cur.execute(
                "SELECT payload FROM review_jobs WHERE run_id = %s AND status IN ('SUCCEEDED', 'FAILED')", (run_id,)
            )
            row = cur.fetchone()
            return row[0] if row is not None else None

    def replace_rejected_report(self, run_id: str, report: dict, failure: dict) -> None:
        """백엔드가 거부한 보고서가 여전히 미전송 상태라면 실패 통지로 바꾼다."""
        with self._statement() as cur:
            cur.execute(
                "UPDATE review_jobs SET status = 'FAILED', payload = %s "
                "WHERE run_id = %s AND status = 'SUCCEEDED' AND payload = %s",
                (Json(failure), run_id, Json(report)),
            )

    def mark_delivered(self, run_id: str) -> None:
        with self._statement() as cur:
            cur.execute(
                "UPDATE review_jobs SET payload = NULL WHERE run_id = %s AND status IN ('SUCCEEDED', 'FAILED')", (run_id,)
            )

    def elapsed_seconds(self, run_id: str) -> float | None:
        """접수한 뒤 지난 초. DB 시계로 잰다 (워커와 DB 서버의 시계가 달라도 같은 기준)."""
        with self._statement() as cur:
            cur.execute("SELECT EXTRACT(EPOCH FROM now() - accepted_at) FROM review_jobs WHERE run_id = %s", (run_id,))
            row = cur.fetchone()
            return float(row[0]) if row is not None else None

    def previous_attempt(self, job: "ReviewJob") -> str | None:
        """같은 검토 건·단계·입력으로 먼저 접수된 실행의 runId (백엔드 재시도는 입력을 그대로 복사해 새 runId로 보낸다)."""
        with self._statement() as cur:
            cur.execute("""
                SELECT run_id FROM review_jobs
                WHERE review_id = %s AND stage = %s AND input_sha256 = %s AND run_id <> %s
                  AND seq < (SELECT seq FROM review_jobs WHERE run_id = %s)
                ORDER BY seq DESC LIMIT 1
            """, (job.review_id, job.stage, input_fingerprint(job), job.run_id, job.run_id))
            row = cur.fetchone()
            return row[0] if row is not None else None

    def expired_run_ids(self, cutoff: datetime) -> list[str]:
        """체크포인트를 지울 실행: 완료·전송을 마치고 cutoff 전에 끝났거나, RUNNING인 채 cutoff 전에 접수된 실행.

        완료 시각이 없는 예전 행은 접수 시각(칸을 더한 시각)으로 본다. 작업표 행은 지우지 않는다.
        """
        with self._statement() as cur:
            cur.execute("""
                SELECT run_id FROM review_jobs
                WHERE (status IN ('SUCCEEDED', 'FAILED') AND payload IS NULL AND COALESCE(completed_at, accepted_at) < %s)
                   OR (status = 'RUNNING' AND accepted_at < %s)
                ORDER BY seq
            """, (cutoff, cutoff))
            return [row[0] for row in cur.fetchall()]


INPUT_FIELDS = ("stage", "title", "product_category", "channel", "main_ingredients", "recognition_no", "text")


def input_fingerprint(job: "ReviewJob") -> str:
    """재시도를 알아보는 입력 지문. 판정 결과를 바꾸는 입력만 넣는다 (runId·이전 보고서는 빼서 재시도와 같아지게 한다)."""
    values = {name: getattr(job, name) for name in INPUT_FIELDS}
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
