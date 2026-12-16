"""API에서 공통으로 쓰는 의존성: DB 세션, 로그인 사용자 확인, 역할별 접근 제어, Agent 서비스 인증.

사용 예 (검토 흐름·AI 연동 담당 샘플과 같은 이름):

    @router.post("/reviews")
    def create_review(user: Marketer, db: DbSession = Depends(get_db)): ...

- CurrentUser: 로그인만 하면 누구나
- Marketer / Lawyer / Admin: 그 역할만
- Staff: 마케팅·법무 (관리자 제외)
"""

import hmac
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.core.security import hash_token, utcnow
from app.models import Session, User

SESSION_COOKIE = "adguard_session"


def get_db() -> Iterator[DbSession]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@dataclass
class Auth:
    user: User
    session: Session


def get_auth(request: Request, db: DbSession = Depends(get_db)) -> Auth:
    """쿠키의 세션 토큰으로 로그인 사용자를 찾는다. 없거나 만료되면 401 UNAUTHENTICATED."""
    token = request.cookies.get(SESSION_COOKIE)
    # 모든 요청이 거치는 길이라 세션과 사용자를 쿼리 한 번으로 읽는다.
    found = None
    if token:
        found = db.execute(
            select(Session, User).join(User, User.id == Session.user_id).where(Session.token_hash == hash_token(token))
        ).first()
    if found is None:
        raise ApiError(401, "UNAUTHENTICATED", "로그인이 필요합니다.")
    session, user = found
    if session.expires_at <= utcnow() or user.status != "ACTIVE":
        raise ApiError(401, "UNAUTHENTICATED", "로그인이 필요합니다.")
    return Auth(user=user, session=session)


def get_current_user(auth: Auth = Depends(get_auth)) -> User:
    return auth.user


def require_roles(*roles: str) -> Callable[[User], User]:
    """허용한 역할이 아니면 403 FORBIDDEN."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise ApiError(403, "FORBIDDEN", "이 화면을 사용할 권한이 없습니다.")
        return user

    return checker


CurrentUser = Annotated[User, Depends(get_current_user)]
Marketer = Annotated[User, Depends(require_roles("MARKETING"))]
Lawyer = Annotated[User, Depends(require_roles("LEGAL"))]
Admin = Annotated[User, Depends(require_roles("ADMIN"))]
Staff = Annotated[User, Depends(require_roles("MARKETING", "LEGAL"))]


def verify_agent_token(authorization: Annotated[str | None, Header()] = None) -> None:
    """Agent → 백엔드 완료 통지용 서비스 인증. 헤더 `Authorization: Bearer {AGENT_TOKEN}`.

    토큰을 바꾸는 동안에는 AGENT_TOKEN_EXTRA도 받는다. 설정된 토큰이 없으면 모든 요청을 거절한다.
    """
    given = authorization or ""
    # 첫 번째가 맞아도 나머지와 모두 비교한다 (어느 토큰이 맞았는지 응답 시간으로 드러나지 않게)
    matches = [hmac.compare_digest(given, f"Bearer {t}") for t in settings.accepted_agent_tokens]
    if not any(matches):
        raise ApiError(401, "UNAUTHENTICATED", "서비스 인증에 실패했습니다.")


def lock_actor(db: DbSession, user: User, role: str) -> User:
    """일을 만드는 API(검토 요청·AI 추천·재심의·재시도·법무 요청·검토 시작·의견 전송)의 첫 단계 (설계서 3장).

    같은 트랜잭션에서 요청한 사람의 users 행을 공유 잠금(FOR SHARE)으로 다시 읽어, 지금도 ACTIVE이고 역할이 맞는지 확인한다.
    관리자가 같은 사람을 비활성화·이관·삭제하는 중이면(FOR UPDATE) 그쪽이 끝날 때까지 기다린 뒤 다시 확인한다.
    잠금 순서는 항상 users → 업무 테이블이다. 비활성·삭제·역할 변경이면 403 FORBIDDEN.
    """
    locked = db.get(User, user.id, with_for_update={"read": True}, populate_existing=True)
    if locked is None or locked.status != "ACTIVE" or locked.role != role:
        raise ApiError(403, "FORBIDDEN", "이 작업을 할 수 있는 계정 상태가 아닙니다.")
    return locked
