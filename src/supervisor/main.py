"""백엔드 작업을 접수하는 Agent HTTP 서비스."""

import os
from hmac import compare_digest
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .review_jobs import COMPLETED_STATUSES, ReviewJob, ReviewJobStore, RunIdConflict, job_database_url


def create_app(store: ReviewJobStore, token: str, extra_token: str = "") -> FastAPI:
    app = FastAPI(title="AdGuard Agent")
    bearer = HTTPBearer(auto_error=False)
    tokens = tuple(value.encode() for value in (token, extra_token) if value)

    def authenticate(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> None:
        if credentials is None or not any(compare_digest(credentials.credentials.encode(), value) for value in tokens):
            raise HTTPException(status_code=401, detail="Agent 서비스 인증이 필요합니다.", headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(RequestValidationError)
    async def invalid_job(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "작업 요청 형식이 올바르지 않습니다."})

    @app.post("/internal/v1/review-jobs", status_code=202, dependencies=[Depends(authenticate)])
    def receive_job(job: ReviewJob, response: Response) -> dict[str, str]:
        try:
            status = store.accept(job)
        except RunIdConflict as exc:
            raise HTTPException(status_code=409, detail="runId가 다른 검토 건 또는 단계에 이미 사용됐습니다.") from exc
        if status in COMPLETED_STATUSES:
            response.status_code = 200
        return {"runId": job.run_id, "runStatus": status}

    return app


def create_app_from_env() -> FastAPI:
    return create_app(ReviewJobStore(job_database_url()), os.environ.get("AGENT_TOKEN", ""), os.environ.get("AGENT_TOKEN_EXTRA", ""))
