"""DB 테이블 정의. 기준: ERD v0.5 (API 설계서 v5.3 부록 A)

- 테이블을 바꾸려면 이 파일을 고친 뒤 새 마이그레이션을 만든다 (README 참고).
- 시각은 모두 timezone 포함(timestamptz)으로 저장한다.
- 코드 값(역할, 상태 등)은 varchar 문자열로 저장한다.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

ID = String(32)
CODE = String(32)
TS = DateTime(timezone=True)


class User(Base):
    """사용자. 삭제하면 행은 남기고 개인정보만 덮어씀(status=DELETED, '삭제된 사용자')."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(ID, primary_key=True)  # 예: usr_001
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)  # 로그인 아이디
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(CODE)  # MARKETING, LEGAL, ADMIN
    status: Mapped[str] = mapped_column(CODE, server_default="ACTIVE")  # ACTIVE, INACTIVE, DELETED
    must_change_password: Mapped[bool | None] = mapped_column(Boolean, server_default=text("true"))
    last_login_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime | None] = mapped_column(TS)


class Review(Base):
    """광고 검토 건."""

    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(ID, primary_key=True)  # 예: revw_001
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(200))
    product_category: Mapped[str] = mapped_column(CODE)  # HEALTH_FUNCTIONAL_FOOD, GENERAL_FOOD, CHILDREN_PREFERRED_FOOD
    channel: Mapped[str] = mapped_column(CODE)  # 게시 채널: DETAIL_PAGE, SNS, BANNER
    main_ingredients: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))  # 주요 원료명
    recognition_no: Mapped[str | None] = mapped_column(String(20))  # 기능성원료 인정번호 YYYY-N. 건강기능식품만, 없으면 null
    # 추천받을 때 사용자가 보완한 제품 정보 {neededInfo 코드: 내용}. 처음 제출한 값(main_ingredients·text)은 바꾸지 않는다
    additional_product_info: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    text: Mapped[str] = mapped_column(Text)  # 처음 입력한 원문
    closed_type: Mapped[str | None] = mapped_column(CODE)  # PUBLISHED, CANCELED
    closed_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime | None] = mapped_column(TS)
    updated_at: Mapped[datetime | None] = mapped_column(TS)


class Attachment(Base):
    __tablename__ = "attachments"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))  # pdf, xlsx, docx
    size: Mapped[int] = mapped_column(Integer)  # 바이트. 제출당 합계 10MB 이하
    storage_key: Mapped[str] = mapped_column(String(255))
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime | None] = mapped_column(TS)


class ReviewAttachment(Base):
    __tablename__ = "review_attachments"
    __table_args__ = (PrimaryKeyConstraint("review_id", "attachment_id"),)

    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.id"))
    attachment_id: Mapped[str] = mapped_column(ForeignKey("attachments.id"))


class ReviewRun(Base):
    """실행 1번. 재시도는 최초 실행별 최대 2회."""

    __tablename__ = "review_runs"
    __table_args__ = (
        # 광고 건 하나에 실행 중(QUEUED·RUNNING)인 실행은 최대 1개 (설계서 3장)
        Index(
            "uq_review_runs_one_active",
            "review_id",
            unique=True,
            postgresql_where=text("status IN ('QUEUED', 'RUNNING')"),
        ),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True)  # 예: run_001
    review_id: Mapped[str | None] = mapped_column(ForeignKey("reviews.id"))
    stage: Mapped[str] = mapped_column(CODE)  # AI_SCREENING, RA_SUGGEST, RA_RECHECK
    status: Mapped[str] = mapped_column(CODE)  # QUEUED, RUNNING, SUCCEEDED, FAILED
    attempt: Mapped[int | None] = mapped_column(Integer, server_default=text("1"))
    retry_of: Mapped[str | None] = mapped_column(ForeignKey("review_runs.id"))
    error_code: Mapped[str | None] = mapped_column(String(50))  # 예: RUN_TIMEOUT
    error_message: Mapped[str | None] = mapped_column(String(500))
    error_retryable: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime | None] = mapped_column(TS)
    updated_at: Mapped[datetime | None] = mapped_column(TS)
    started_at: Mapped[datetime | None] = mapped_column(TS)
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    suggestion: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # RA_SUGGEST만. 모양은 reviews/suggestions.py
    suggest_request: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # RA_SUGGEST만: {emphasisPoints, baseCopy, additionalProductInfo, skippedInfo}. 재시도하면 그대로 복사
    input_text: Mapped[str | None] = mapped_column(Text)  # RA_RECHECK만: 재심의할 문구(추천 문구 또는 직접 수정한 문구). 재시도하면 그대로 복사


class ReviewRunEvent(Base):
    """심의 진행 기록 (실시간 경로 추적). 실행당 seq 1~300, 같은 seq는 한 번만 저장."""

    __tablename__ = "review_run_events"
    __table_args__ = (PrimaryKeyConstraint("run_id", "seq"),)

    run_id: Mapped[str] = mapped_column(ForeignKey("review_runs.id"))
    seq: Mapped[int] = mapped_column(Integer)
    step: Mapped[str] = mapped_column(CODE)  # ACCEPTED, QUERY_EXPANDED, CANDIDATES_FOUND, LEGAL_TRACE, ...
    kind: Mapped[str | None] = mapped_column(CODE)  # LEGAL_TRACE만: LOOKING, FOUND, HOP, DROPPED, SELECTED, ...
    status: Mapped[str] = mapped_column(CODE)  # STARTED, DONE, SKIPPED, FAILED
    occurred_at: Mapped[datetime] = mapped_column(TS)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # 단계별 데이터, 16KB 이하
    received_at: Mapped[datetime | None] = mapped_column(TS)


class Report(Base):
    """보고서. 실행 1번 = 보고서 1개. 재심의마다 version이 오름."""

    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("review_id", "version"),)

    run_id: Mapped[str] = mapped_column(ForeignKey("review_runs.id"), primary_key=True)
    review_id: Mapped[str | None] = mapped_column(ForeignKey("reviews.id"))
    stage: Mapped[str] = mapped_column(CODE)  # AI_SCREENING, RA_RECHECK
    version: Mapped[int] = mapped_column(Integer)
    reviewed_text: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(CODE)  # SUITABLE, UNSUITABLE
    summary: Mapped[str] = mapped_column(Text)
    improvement_note: Mapped[str | None] = mapped_column(Text)
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # "법무 검토 필요" 표시 이유 [{rule, message, evidenceIds}]. 판정(decision)과 별개이고, 없으면 []
    legal_check_flags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime | None] = mapped_column(TS)


class LegalSubmission(Base):
    """법무 검토 요청 건."""

    __tablename__ = "legal_submissions"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    review_id: Mapped[str | None] = mapped_column(ForeignKey("reviews.id"))
    report_run_id: Mapped[str | None] = mapped_column(ForeignKey("reports.run_id"), unique=True)
    sender_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(CODE)  # PENDING, IN_REVIEW, OPINION_SENT
    reason: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(TS)
    started_at: Mapped[datetime | None] = mapped_column(TS)
    decided_at: Mapped[datetime | None] = mapped_column(TS)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    type: Mapped[str] = mapped_column(CODE)
    message: Mapped[str] = mapped_column(String(500))
    review_id: Mapped[str | None] = mapped_column(ID)  # ERD에 외래키 없음
    submission_id: Mapped[str | None] = mapped_column(ID)  # ERD에 외래키 없음
    menu: Mapped[str | None] = mapped_column(CODE)  # INBOX, SENT_LIST
    created_at: Mapped[datetime | None] = mapped_column(TS)
    read_at: Mapped[datetime | None] = mapped_column(TS)


class MenuSeen(Base):
    __tablename__ = "menu_seen"
    __table_args__ = (PrimaryKeyConstraint("user_id", "menu"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    menu: Mapped[str] = mapped_column(CODE)
    seen_at: Mapped[datetime | None] = mapped_column(TS)


class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    operation: Mapped[str] = mapped_column(CODE)
    target_label: Mapped[str | None] = mapped_column(String(255))
    occurred_at: Mapped[datetime] = mapped_column(TS)


class Session(Base):
    """로그인 세션. 로그인 1번 = 행 1개. 만료는 로그인 시점 + 8시간 고정."""

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # 쿠키 값의 SHA-256
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(TS)
    expires_at: Mapped[datetime] = mapped_column(TS, index=True)


class LawProvision(Base):
    """자료실 법령 원문 검색용 조문 사본 (법무만). 원본은 Agent가 읽는 data/data_chunking/text_chunks.jsonl.

    현행 법률·시행령·시행규칙·고시만 넣는다. 파일 지문이 바뀌면 통째로 다시 넣는다 (app/library/laws.py).
    검색은 search_text의 pg_trgm GIN 색인을 쓴다 (pg_trgm 확장 필요, 마이그레이션이 켠다).
    """

    __tablename__ = "law_provisions"
    __table_args__ = (
        Index("ix_law_provisions_doc_seq", "document_id", "seq"),
        Index("ix_law_provisions_search_trgm", "search_text", postgresql_using="gin", postgresql_ops={"search_text": "gin_trgm_ops"}),
    )

    id: Mapped[str] = mapped_column(String(120), primary_key=True)  # 청크 ID 그대로 (예: 426e03491e10c123:A003:P001)
    document_id: Mapped[str] = mapped_column(String(80))
    doc_title: Mapped[str] = mapped_column(String(300))  # 예: 식품 등의 표시ㆍ광고에 관한 법률 시행령
    doc_kind: Mapped[str] = mapped_column(CODE)  # LAW(법률), DECREE(시행령), RULE(시행규칙), NOTICE(고시·규정)
    ref: Mapped[str] = mapped_column(String(120))  # 예: 제3조제1항, 별표 1 제1호 다목. 번호가 없는 고시 문단은 ""
    heading: Mapped[str] = mapped_column(String(300))  # 조 제목·별표 제목 (예: 부당한 표시 또는 광고의 내용)
    text: Mapped[str] = mapped_column(Text)
    depth: Mapped[int] = mapped_column(Integer)  # 원문 팝업 들여쓰기: 0 조·별표, 1 항·호, 2 목
    seq: Mapped[int] = mapped_column(Integer)  # 문서 안 순서 (원문 팝업 목차 순서)
    group_id: Mapped[str] = mapped_column(String(120))  # 원문 팝업에 함께 보일 단위: 같은 조(문서:A003) 또는 같은 별표
    search_text: Mapped[str] = mapped_column(Text)  # 검색 대상: 법령 이름 + 조문 번호 + 본문


class LawImport(Base):
    """법령 사본을 마지막으로 넣은 기록. 행 1개(name=text_chunks). 파일 지문이 같으면 다시 넣지 않는다."""

    __tablename__ = "law_imports"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    row_count: Mapped[int] = mapped_column(Integer)
    loaded_at: Mapped[datetime] = mapped_column(TS)


class CaseBundle(Base):
    """자료실 사례 묶음. 해석을 적어 [규칙으로 등록]하면 같은 행이 사내 검토 규칙이 된다 (지우지 않음).

    status: DRAFTING(해석 작성 중) → REGISTERED(규칙 등록됨). 등록 후에는 해석·사례를 바꾸지 않고
    AI 학습 자료 포함 여부(in_training)만 바꾼다.
    """

    __tablename__ = "case_bundles"

    id: Mapped[str] = mapped_column(ID, primary_key=True)  # 예: bnd_001
    name: Mapped[str] = mapped_column(String(100), unique=True)  # 묶음 이름 (예: 속 편한)
    note: Mapped[str | None] = mapped_column(String(300))  # 묶은 이유 (선택)
    status: Mapped[str] = mapped_column(CODE)  # DRAFTING, REGISTERED
    expression: Mapped[str | None] = mapped_column(String(200))  # 해석: "{expression}"은(는)
    meaning: Mapped[str | None] = mapped_column(String(300))  # 해석: {meaning}(으)로 해석될 필요가 있다
    reason: Mapped[str | None] = mapped_column(Text)  # 그렇게 보는 이유
    result: Mapped[str | None] = mapped_column(CODE)  # 적용 결과: NEEDS_FIX(보완 필요), UNSUITABLE(부적합). '적합'은 없음
    # 근거 조문 [{provisionId, docTitle, ref, text}]. 법령 사본을 다시 넣어도 그대로 남도록 고른 때의 내용을 저장한다
    provisions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    in_training: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))  # AI 학습 자료에 넣기
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(TS)
    updated_at: Mapped[datetime] = mapped_column(TS)
    registered_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    registered_at: Mapped[datetime | None] = mapped_column(TS)


class BundleCase(Base):
    """묶음에 든 사례 = "법무 검토 필요" 표시가 붙어 법무로 넘어온 검토 요청 1건. 한 건은 한 묶음에만 들어간다."""

    __tablename__ = "bundle_cases"

    submission_id: Mapped[str] = mapped_column(ForeignKey("legal_submissions.id"), primary_key=True)
    bundle_id: Mapped[str] = mapped_column(ForeignKey("case_bundles.id"), index=True)
    added_at: Mapped[datetime] = mapped_column(TS)


class BundleEvent(Base):
    """묶음·규칙 변경 기록 (규칙 상세의 '변경 기록'). 누가 언제 무엇을 했는지 남긴다."""

    __tablename__ = "bundle_events"

    id: Mapped[str] = mapped_column(ID, primary_key=True)  # 예: bev_001
    bundle_id: Mapped[str] = mapped_column(ForeignKey("case_bundles.id"), index=True)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    # CREATED, CASES_ADDED, CASE_REMOVED, REGISTERED, TRAINING_ON, TRAINING_OFF
    action: Mapped[str] = mapped_column(CODE)
    detail: Mapped[str | None] = mapped_column(String(300))
    occurred_at: Mapped[datetime] = mapped_column(TS)


class IdempotencyKey(Base):
    """중복 요청 방지 키."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (PrimaryKeyConstraint("user_id", "key"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    key: Mapped[str] = mapped_column(String(100))
    request_hash: Mapped[str | None] = mapped_column(String(64))
    status_code: Mapped[int | None] = mapped_column(Integer)
    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime | None] = mapped_column(TS)
