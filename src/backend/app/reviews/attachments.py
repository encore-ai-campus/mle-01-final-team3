"""첨부 파일. 설계서 6장 '[파일 첨부]'.

- POST /api/v1/attachments: 마케팅 담당자가 파일을 1개씩 올린다 (.pdf·.xlsx·.docx).
- 검토 요청(POST /reviews)에는 attachmentIds만 보낸다. 합계 10MB를 넘으면 413.
- 첨부 파일은 검토 건에만 보관하며 Agent 작업 요청에는 포함하지 않는다.
- 로그인한 직원은 GET /api/v1/attachments/{attachmentId}로 검토 건에 연결된 파일을 내려받는다.
- 이전 내부 서명 URL은 호환성을 위해 유지한다. 서버 접속 로그에는 서명을 가린다.
"""

import hashlib
import hmac
import logging
import re
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.config import settings
from app.core.deps import Marketer, Staff, get_db
from app.core.errors import ApiError
from app.core.ids import new_id
from app.core.security import utcnow
from app.models import Attachment, LegalSubmission, ReviewAttachment, User

router = APIRouter()
internal_router = APIRouter()

LIMIT_BYTES = 10 * 1024 * 1024  # 제출당 합계 10MB
FILENAME_MAX = 255  # attachments.filename String(255)
# attachments.content_type에는 파일 종류(pdf·xlsx·docx)를 저장하고, 내려받을 때 MIME 타입으로 바꾼다.
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
SIGNED_URL_SECONDS = 600  # 10분
_CHUNK = 1024 * 1024


def _too_large() -> ApiError:
    return ApiError(413, "ATTACHMENT_LIMIT_EXCEEDED", "첨부 파일은 합계 10MB까지 올릴 수 있습니다.")


def _file_path(storage_key: str) -> Path:
    return Path(settings.attachment_dir) / storage_key


@router.post(
    "/attachments",
    status_code=201,
    summary="[파일 첨부] (M-8)",
    description=".pdf·.xlsx·.docx만. 형식 오류 415 UNSUPPORTED_FILE_TYPE(M-13), 10MB 초과 413 ATTACHMENT_LIMIT_EXCEEDED(M-14)",
)
def upload_attachment(
    user: Marketer,
    file: UploadFile = File(...),
    purpose: Literal["AD_COPY"] = Form("AD_COPY"),
    db: DbSession = Depends(get_db),
):
    filename = Path(file.filename or "").name
    ext = Path(filename).suffix.lower()
    file_type = ext.removeprefix(".")
    if file_type not in MEDIA_TYPES:
        raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "PDF, Excel, Word 파일만 첨부할 수 있습니다.")
    if len(filename) > FILENAME_MAX:
        raise ApiError(
            422, "VALIDATION_ERROR", f"파일 이름은 {FILENAME_MAX}자까지 쓸 수 있습니다.",
            field_errors=[{"field": "filename", "code": "INVALID"}],
        )  # fmt: skip

    attachment_id = new_id(db, "att")
    storage_key = f"{attachment_id}{ext}"
    path = _file_path(storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with path.open("wb") as out:
            while chunk := file.file.read(_CHUNK):
                size += len(chunk)
                if size > LIMIT_BYTES:
                    raise _too_large()
                out.write(chunk)
        db.add(
            Attachment(
                id=attachment_id,
                filename=filename,
                content_type=file_type,
                size=size,
                storage_key=storage_key,
                uploaded_by=user.id,
                created_at=utcnow(),
            )
        )
        db.commit()
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return {"attachmentId": attachment_id, "filename": filename, "size": size}


def check_review_attachments(db: DbSession, user: User, attachment_ids: list[str]) -> list[str]:
    """검토 요청에 붙일 파일 확인. 없는 파일·남이 올린 파일·이미 다른 검토 건에 붙은 파일은 422, 합계 10MB 초과는 413."""
    ids = list(dict.fromkeys(attachment_ids))  # 중복 제거, 순서 유지
    if not ids:
        return []
    found = {a.id: a for a in db.scalars(select(Attachment).where(Attachment.id.in_(ids)))}
    used = set(db.scalars(select(ReviewAttachment.attachment_id).where(ReviewAttachment.attachment_id.in_(ids))))
    bad = [
        {"field": f"attachmentIds[{i}]", "code": "INVALID"}
        for i, aid in enumerate(ids)
        if aid not in found or found[aid].uploaded_by != user.id or aid in used
    ]
    if bad:
        raise ApiError(422, "VALIDATION_ERROR", "첨부 파일을 다시 올려 주세요.", field_errors=bad)
    if sum(found[aid].size for aid in ids) > LIMIT_BYTES:
        raise _too_large()
    return ids


def review_attachment_list(db: DbSession, review_id: str) -> list[dict]:
    """검토 건에 저장된 파일 메타데이터. 파일 내용은 보고서 응답에 넣지 않는다."""
    attachments = db.scalars(
        select(Attachment)
        .join(ReviewAttachment, ReviewAttachment.attachment_id == Attachment.id)
        .where(ReviewAttachment.review_id == review_id)
        .order_by(Attachment.created_at, Attachment.id)
    ).all()
    return [{"attachmentId": item.id, "filename": item.filename, "size": item.size} for item in attachments]


@router.get("/attachments/{attachmentId}", response_class=FileResponse, summary="검토 건 첨부 파일 다운로드")
def download_review_attachment(
    attachmentId: str,
    user: Staff,
    db: DbSession = Depends(get_db),
):
    link = db.scalar(select(ReviewAttachment).where(ReviewAttachment.attachment_id == attachmentId))
    if link is None:
        raise ApiError(404, "NOT_FOUND", "첨부 파일을 찾을 수 없습니다.")
    if user.role == "LEGAL" and db.scalar(
        select(LegalSubmission.id).where(LegalSubmission.review_id == link.review_id).limit(1)
    ) is None:
        raise ApiError(404, "NOT_FOUND", "첨부 파일을 찾을 수 없습니다.")
    attachment = db.get(Attachment, attachmentId)
    if attachment is None or not _file_path(attachment.storage_key).is_file():
        raise ApiError(404, "NOT_FOUND", "첨부 파일을 찾을 수 없습니다.")
    return FileResponse(
        _file_path(attachment.storage_key),
        media_type=MEDIA_TYPES.get(attachment.content_type, "application/octet-stream"),
        filename=attachment.filename,
        headers={"Cache-Control": "private, no-store"},
    )


# ---------- Agent용 서명 URL ----------


def _signature(key: str, attachment_id: str, expires: int) -> str:
    return hmac.new(key.encode(), f"{attachment_id}:{expires}".encode(), hashlib.sha256).hexdigest()


def signed_url(attachment_id: str) -> str:
    expires = int(time.time()) + SIGNED_URL_SECONDS
    base = settings.public_base_url.rstrip("/")
    sig = _signature(settings.agent_token, attachment_id, expires)
    return f"{base}/internal/v1/attachments/{attachment_id}?expires={expires}&sig={sig}"


def _valid_signature(attachment_id: str, expires: int, sig: str) -> bool:
    """받는 토큰(AGENT_TOKEN·AGENT_TOKEN_EXTRA) 중 하나로 만든 서명이면 맞다. 토큰이 없으면 항상 틀림."""
    matches = [hmac.compare_digest(sig, _signature(t, attachment_id, expires)) for t in settings.accepted_agent_tokens]
    return any(matches)


_SIG_VALUE = re.compile(r"(?<=[?&]sig=)[^&\s\"]+")


class HideSignature(logging.Filter):
    """로그 문장에 들어간 첨부 다운로드 주소의 서명(sig) 값을 ***로 바꾼다.

    서버 접속 로그(uvicorn.access)는 요청 주소를 쿼리까지 남겨서, 그대로 두면 10분 동안 쓸 수 있는 주소가 로그에 남는다.
    app/main.py에서 uvicorn.access 로거에 붙인다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _SIG_VALUE.sub("***", record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_SIG_VALUE.sub("***", a) if isinstance(a, str) else a for a in record.args)
        return True


@internal_router.get(
    "/attachments/{attachmentId}",
    summary="첨부 파일 내려받기 (Agent, 서명 URL)",
    description="기존 내부 서명 URL. 10분 유효. 서명이 틀리거나 만료되면 401",
    response_class=FileResponse,
)
def download_attachment(
    attachmentId: str,
    expires: int = Query(...),
    sig: str = Query(...),
    db: DbSession = Depends(get_db),
):
    if expires < int(time.time()) or not _valid_signature(attachmentId, expires, sig):
        raise ApiError(401, "UNAUTHENTICATED", "파일 주소가 만료되었거나 올바르지 않습니다.")
    attachment = db.get(Attachment, attachmentId)
    if attachment is None or not _file_path(attachment.storage_key).is_file():
        raise ApiError(404, "NOT_FOUND", "파일을 찾을 수 없습니다.")
    return FileResponse(
        _file_path(attachment.storage_key), media_type=MEDIA_TYPES.get(attachment.content_type, "application/octet-stream"), filename=attachment.filename
    )
