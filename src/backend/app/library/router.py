"""자료실 API (법무 담당자만). 시안 LR-1~5 (법령 원문).

GET   /library/laws?q=&kind=&limit=                 법령 원문 검색 (LR-1~4)
GET   /library/laws/{provisionId}                   원문 팝업: 같은 조·별표 전체와 목차 (LR-5)

사례 모아보기·사내 검토 규칙(LR-12~45)은 범위를 다시 정한 뒤 붙인다.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.core.deps import Lawyer, get_db
from app.core.errors import ApiError
from app.library.laws import search_provisions
from app.models import LawProvision

router = APIRouter(prefix="/library")


def provision_view(p: LawProvision) -> dict:
    return {
        "provisionId": p.id,
        "documentId": p.document_id,
        "docTitle": p.doc_title,
        "docKind": p.doc_kind,
        "ref": p.ref,
        "heading": p.heading,
        "text": p.text,
        "depth": p.depth,
    }


@router.get("/laws", summary="법령 원문 검색 (LR-1~4)",
            description="띄어쓰기로 나눈 낱말이 모두 들어간 현행 조문(법령 이름·조문 번호·본문). 조문 번호·제목에 들어 있으면 앞에 온다. "
            "kind: LAW(법률)·DECREE(시행령)·RULE(시행규칙)·NOTICE(고시). total은 전체 건수, items는 limit건까지")  # fmt: skip
def search_laws(
    user: Lawyer,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    kind: Literal["LAW", "DECREE", "RULE", "NOTICE"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    db: DbSession = Depends(get_db),
):
    if not q.strip():
        raise ApiError(422, "VALIDATION_ERROR", "검색어를 입력해 주세요.", field_errors=[{"field": "q", "code": "REQUIRED"}])
    rows, total = search_provisions(db, q, kind, limit)
    return {"items": [provision_view(p) for p in rows], "total": total}


@router.get("/laws/{provisionId}", summary="법령 원문 팝업 (LR-5)",
            description="고른 조문이 든 조·별표 전체(group)와 그 법령의 목차(toc: 조·별표 첫 줄). 목차를 누르면 그 항목 ID로 다시 부른다")  # fmt: skip
def get_law(provisionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    p = db.get(LawProvision, provisionId)
    if p is None:
        raise ApiError(404, "NOT_FOUND", "조문을 찾을 수 없습니다. 법령 사본이 새로 들어왔을 수 있으니 다시 검색해 주세요.")
    group = db.scalars(
        select(LawProvision).where(LawProvision.document_id == p.document_id, LawProvision.group_id == p.group_id).order_by(LawProvision.seq)
    ).all()
    if len(group) <= 1 and not p.ref:  # 번호 없는 고시 문단은 앞뒤 문단을 함께 보여 준다
        group = db.scalars(
            select(LawProvision).where(LawProvision.document_id == p.document_id, LawProvision.seq.between(p.seq - 5, p.seq + 10))
            .order_by(LawProvision.seq)
        ).all()  # fmt: skip
    # 목차: 그룹마다 첫 줄 하나 (조·별표 단위)
    firsts = (
        select(LawProvision.group_id, func.min(LawProvision.seq).label("seq"))
        .where(LawProvision.document_id == p.document_id, LawProvision.ref != "")
        .group_by(LawProvision.group_id).subquery()
    )  # fmt: skip
    toc = db.execute(
        select(LawProvision.id, LawProvision.ref, LawProvision.heading)
        .join(firsts, (LawProvision.group_id == firsts.c.group_id) & (LawProvision.seq == firsts.c.seq))
        .where(LawProvision.document_id == p.document_id).order_by(LawProvision.seq).limit(400)
    ).all()  # fmt: skip
    return {
        "provision": provision_view(p),
        "group": [provision_view(g) for g in group],
        "toc": [{"provisionId": i, "ref": r, "heading": h} for i, r, h in toc],
    }
