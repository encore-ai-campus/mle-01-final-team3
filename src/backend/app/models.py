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
    net_weight: Mapped[str | None] = mapped_column(String(100))  # 실제 내용량 (예: 400g). 없으면 null
    shelf_life: Mapped[str | None] = mapped_column(String(100))  # 실제 소비기한 (예: 제조일로부터 6개월). 없으면 null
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


class CompanyRule(Base):
    """사내 규칙 (법무만). AI(GPT) 초안을 법무가 승인하면 규칙이 된다. 사용 중(ACTIVE)인 규칙만 적합 보고서와 대조한다."""

    __tablename__ = "company_rules"

    id: Mapped[str] = mapped_column(ID, primary_key=True)  # 예: rule_001
    # MAKING(만드는 중), FAILED(만들지 못함), DRAFT(승인 대기), DROPPED(버림), ACTIVE(사용 중), OFF(꺼짐)
    status: Mapped[str] = mapped_column(CODE)
    number: Mapped[int | None] = mapped_column(Integer, unique=True)  # 화면의 R-1, R-2. 승인할 때 붙인다
    rule: Mapped[str | None] = mapped_column(String(200))  # 규칙 한 문장. 만드는 중이면 null
    product_category: Mapped[str | None] = mapped_column(CODE)  # 적용 분류. null이면 전체
    phrases: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))  # 보고서와 대조할 표현
    law_refs: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))  # 근거 조문
    reason: Mapped[str | None] = mapped_column(Text)  # AI가 적은 공통 이유
    attempt: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))  # 초안 만들기 회차. 늦게 온 예전 결과를 버릴 때 쓴다
    error_code: Mapped[str | None] = mapped_column(String(50))  # FAILED일 때 이유
    drop_reason: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))  # 초안은 자동으로 생기므로 지금은 비어 있다
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(TS)
    updated_at: Mapped[datetime] = mapped_column(TS)
    approved_at: Mapped[datetime | None] = mapped_column(TS)


class CompanyRuleCase(Base):
    """규칙 초안의 재료가 된 사례 (의견을 보낸 법무 검토 건)."""

    __tablename__ = "company_rule_cases"
    __table_args__ = (PrimaryKeyConstraint("rule_id", "submission_id"),)

    rule_id: Mapped[str] = mapped_column(ForeignKey("company_rules.id"))
    submission_id: Mapped[str] = mapped_column(ForeignKey("legal_submissions.id"), index=True)


class RuleCheck(Base):
    """법무 검토 건을 사내 규칙과 대조한 결과. 접수될 때 한 번 저장하고, 규칙이 나중에 바뀌어도 그대로 둔다.

    법무 API에서만 내보낸다. 마케팅 응답과 Agent(챗봇) 요청에는 넣지 않는다.
    """

    __tablename__ = "rule_checks"

    submission_id: Mapped[str] = mapped_column(ForeignKey("legal_submissions.id"), primary_key=True)
    status: Mapped[str] = mapped_column(CODE)  # DONE, FAILED
    # 대조한 규칙마다 1개 [{ruleId, code, rule, lawRefs, hit, matches: [{phrase, text}]}]. 안 걸린 규칙도 남긴다
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    checked_at: Mapped[datetime] = mapped_column(TS)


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
