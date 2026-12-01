"""백엔드 작업 요청 모델과 Agent 실행 큐."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel


Text = Annotated[str, StringConstraints(pattern=r"\S")]
JobStatus = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]
CompletedStatus = Literal["SUCCEEDED", "FAILED"]
COMPLETED_STATUSES = ("SUCCEEDED", "FAILED")


def job_db_path() -> Path:
    default = Path(__file__).resolve().parents[2] / "var" / "agent" / "db.sqlite3"
    return Path(os.environ.get("AGENT_JOB_DB_PATH") or default)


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
    text: Text
    attachments: list[AttachmentReference] = Field(default_factory=list)
    base_report_run_id: Text | None = None
    base_report: dict[str, Any] | None = None
    initial_report: dict[str, Any] | None = None
    legal_opinion: Text | None = None


class RunIdConflict(Exception):
    """이미 접수한 runId를 다른 검토 건 또는 단계에 재사용했다."""


class ReviewJobStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS review_jobs (
                    run_id TEXT NOT NULL PRIMARY KEY,
                    review_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')),
                    payload TEXT
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def accept(self, job: ReviewJob) -> JobStatus:
        """처음 받은 본문을 한 번 저장하고 현재 상태를 반환한다."""
        with closing(self._connect()) as db, db:
            db.execute(
                """
                INSERT INTO review_jobs (run_id, review_id, stage, status, payload)
                VALUES (?, ?, ?, 'QUEUED', ?) ON CONFLICT(run_id) DO NOTHING
                """,
                (job.run_id, job.review_id, job.stage, job.model_dump_json(by_alias=True)),
            )
            review_id, stage, status = db.execute(
                "SELECT review_id, stage, status FROM review_jobs WHERE run_id = ?", (job.run_id,)
            ).fetchone()
            if (review_id, stage) != (job.review_id, job.stage):
                raise RunIdConflict
            return cast(JobStatus, status)

    def claim_next(self) -> ReviewJob | None:
        """가장 먼저 접수된 작업을 실행 중으로 전환해 워커 하나에 전달한다."""
        with closing(self._connect()) as db, db:
            row = db.execute("""
                UPDATE review_jobs SET status = 'RUNNING'
                WHERE run_id = (
                    SELECT run_id FROM review_jobs WHERE status = 'QUEUED' ORDER BY rowid LIMIT 1
                )
                RETURNING payload
            """).fetchone()
            return ReviewJob.model_validate_json(row[0]) if row is not None else None

    def claim_review(self, run_id: str) -> ReviewJob | None:
        """지정된 심의·재심의 작업을 한 번만 가져온다."""
        with closing(self._connect()) as db, db:
            row = db.execute("""
                UPDATE review_jobs SET status = 'RUNNING'
                WHERE run_id = ? AND status = 'QUEUED' AND stage IN ('AI_SCREENING', 'RA_RECHECK')
                RETURNING payload
            """, (run_id,)).fetchone()
            return ReviewJob.model_validate_json(row[0]) if row is not None else None

    def mark_completed(self, run_id: str, status: CompletedStatus, completion: dict | None = None) -> bool:
        """완료 상태와 미전송 완료 통지를 함께 기록한다."""
        if status not in COMPLETED_STATUSES:
            raise ValueError("완료 상태는 SUCCEEDED 또는 FAILED여야 합니다.")
        payload = json.dumps(completion, ensure_ascii=False) if completion is not None else None
        with closing(self._connect()) as db, db:
            result = db.execute(
                "UPDATE review_jobs SET status = ?, payload = ? WHERE run_id = ? AND status = 'RUNNING'",
                (status, payload, run_id),
            )
            return result.rowcount == 1

    def pending_completion(self, run_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT payload FROM review_jobs WHERE run_id = ? AND status IN ('SUCCEEDED', 'FAILED')", (run_id,)
            ).fetchone()
            return json.loads(row[0]) if row is not None and row[0] is not None else None

    def replace_rejected_report(self, run_id: str, report: dict, failure: dict) -> None:
        """백엔드가 거부한 보고서가 여전히 미전송 상태라면 실패 통지로 바꾼다."""
        with closing(self._connect()) as db, db:
            db.execute(
                "UPDATE review_jobs SET status = 'FAILED', payload = ? "
                "WHERE run_id = ? AND status = 'SUCCEEDED' AND payload = ?",
                (json.dumps(failure, ensure_ascii=False), run_id, json.dumps(report, ensure_ascii=False)),
            )

    def mark_delivered(self, run_id: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "UPDATE review_jobs SET payload = NULL WHERE run_id = ? AND status IN ('SUCCEEDED', 'FAILED')", (run_id,)
            )
