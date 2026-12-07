"""백엔드 작업 요청 모델과 Agent 실행 큐.

큐는 PostgreSQL에 둔다. 백엔드 DB와 섞지 않도록 Agent 전용 DB·계정(AGENT_DATABASE_URL)을 쓰고,
테이블(review_jobs)도 Agent가 직접 만든다 (백엔드 Alembic 마이그레이션에 넣지 않는다).
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal, cast

import psycopg2
from psycopg2.extensions import cursor as Cursor
from psycopg2.extras import Json
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel


Text = Annotated[str, StringConstraints(pattern=r"\S")]
JobStatus = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]
CompletedStatus = Literal["SUCCEEDED", "FAILED"]
COMPLETED_STATUSES = ("SUCCEEDED", "FAILED")


def job_database_url() -> str:
    url = os.environ.get("AGENT_DATABASE_URL", "")
    if not url:
        raise RuntimeError("AGENT_DATABASE_URL이 필요합니다. 백엔드 DB와 다른 Agent 전용 DB를 지정하세요.")
    return url


class AttachmentReference(BaseModel):
    attachment_id: Text = Field(alias="attachmentId")
    filename: Text
    url: Text


class ReviewJob(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="allow")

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


class RunIdConflict(Exception):
    """이미 접수한 runId를 다른 검토 건 또는 단계에 재사용했다."""


class ReviewJobStore:
    def __init__(self, url: str) -> None:
        # 백엔드 .env처럼 SQLAlchemy 형식(postgresql+psycopg2://)으로 적어도 받는다
        self.dsn = url.replace("postgresql+psycopg2://", "postgresql://", 1)
        with self._tx() as cur:
            # 접수 서버와 워커가 동시에 떠도 테이블은 한 번만 만든다
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('agent.review_jobs'))")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS review_jobs (
                    seq bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
                    run_id text PRIMARY KEY,
                    review_id text NOT NULL,
                    stage text NOT NULL,
                    status text NOT NULL CHECK (status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')),
                    payload jsonb
                )
            """)

    @contextmanager
    def _tx(self) -> Iterator[Cursor]:
        """연결 하나로 트랜잭션 하나를 실행한다. 정상 종료면 commit, 오류면 rollback."""
        conn = psycopg2.connect(self.dsn)
        try:
            with conn, conn.cursor() as cur:
                yield cur
        finally:
            conn.close()

    def accept(self, job: ReviewJob) -> JobStatus:
        """처음 받은 본문을 한 번 저장하고 현재 상태를 반환한다."""
        with self._tx() as cur:
            cur.execute(
                """
                INSERT INTO review_jobs (run_id, review_id, stage, status, payload)
                VALUES (%s, %s, %s, 'QUEUED', %s) ON CONFLICT (run_id) DO NOTHING
                """,
                (job.run_id, job.review_id, job.stage, Json(job.model_dump(mode="json", by_alias=True))),
            )
            cur.execute("SELECT review_id, stage, status FROM review_jobs WHERE run_id = %s", (job.run_id,))
            review_id, stage, status = cur.fetchone()
            if (review_id, stage) != (job.review_id, job.stage):
                raise RunIdConflict
            return cast(JobStatus, status)

    def claim_next(self) -> ReviewJob | None:
        """가장 먼저 접수된 작업을 실행 중으로 전환해 워커 하나에 전달한다. 다른 워커가 잡은 행은 건너뛴다."""
        with self._tx() as cur:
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
        with self._tx() as cur:
            cur.execute("""
                UPDATE review_jobs SET status = 'RUNNING'
                WHERE run_id = %s AND status = 'QUEUED' AND stage IN ('AI_SCREENING', 'RA_SUGGEST', 'RA_RECHECK')
                RETURNING payload
            """, (run_id,))
            row = cur.fetchone()
            return ReviewJob.model_validate(row[0]) if row is not None else None

    def queued_stage(self, run_id: str) -> str | None:
        """아직 아무도 가져가지 않은 작업의 단계. 워커가 검색기를 준비할지 정할 때만 쓴다 (상태는 바꾸지 않는다)."""
        with self._tx() as cur:
            cur.execute("SELECT stage FROM review_jobs WHERE run_id = %s AND status = 'QUEUED'", (run_id,))
            row = cur.fetchone()
            return row[0] if row is not None else None

    def next_actionable_run_id(self) -> str | None:
        """가장 오래된 대기 작업 또는 백엔드 통지가 남은 작업의 runId를 읽는다.

        실행 상태 전환은 run_one의 claim_review가 원자적으로 처리한다.
        """
        with self._tx() as cur:
            cur.execute("""
                SELECT run_id FROM review_jobs
                WHERE status = 'QUEUED'
                   OR (status IN ('SUCCEEDED', 'FAILED') AND payload IS NOT NULL)
                ORDER BY seq LIMIT 1
            """)
            row = cur.fetchone()
            return row[0] if row is not None else None

    def mark_completed(self, run_id: str, status: CompletedStatus, completion: dict | None = None) -> bool:
        """완료 상태와 미전송 완료 통지를 함께 기록한다."""
        if status not in COMPLETED_STATUSES:
            raise ValueError("완료 상태는 SUCCEEDED 또는 FAILED여야 합니다.")
        payload = Json(completion) if completion is not None else None
        with self._tx() as cur:
            cur.execute(
                "UPDATE review_jobs SET status = %s, payload = %s WHERE run_id = %s AND status = 'RUNNING'",
                (status, payload, run_id),
            )
            return cur.rowcount == 1

    def pending_completion(self, run_id: str) -> dict | None:
        with self._tx() as cur:
            cur.execute(
                "SELECT payload FROM review_jobs WHERE run_id = %s AND status IN ('SUCCEEDED', 'FAILED')", (run_id,)
            )
            row = cur.fetchone()
            return row[0] if row is not None else None

    def replace_rejected_report(self, run_id: str, report: dict, failure: dict) -> None:
        """백엔드가 거부한 보고서가 여전히 미전송 상태라면 실패 통지로 바꾼다."""
        with self._tx() as cur:
            cur.execute(
                "UPDATE review_jobs SET status = 'FAILED', payload = %s "
                "WHERE run_id = %s AND status = 'SUCCEEDED' AND payload = %s",
                (Json(failure), run_id, Json(report)),
            )

    def mark_delivered(self, run_id: str) -> None:
        with self._tx() as cur:
            cur.execute(
                "UPDATE review_jobs SET payload = NULL WHERE run_id = %s AND status IN ('SUCCEEDED', 'FAILED')", (run_id,)
            )
