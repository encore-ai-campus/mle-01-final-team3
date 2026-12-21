"""자료실 API (법무 담당자만). 시안 LR-1~5 (법령 원문).

GET   /library/laws?q=&kind=&limit=&offset=         법령 원문 검색 (LR-1~4). q가 비면 전체
GET   /library/laws/{provisionId}/children          처음 화면에서 조를 펼칠 때: 같은 조·별표의 항·호·목
GET   /library/laws/{provisionId}                   원문 팝업: 고른 조문과 그 법령 문서 전체 (LR-5)

사례 모아보기·사내 검토 규칙(LR-12~45)은 범위를 다시 정한 뒤 붙인다.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import defer

from app.core.deps import Lawyer, get_db
from app.core.errors import ApiError
from app.library.laws import list_articles, search_provisions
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
        "groupId": p.group_id,  # 같은 조·별표 (검색 결과를 조 단위로 묶을 때)
    }


@router.get("/laws", summary="법령 원문 검색 (LR-1~4)",
            description="띄어쓰기로 나눈 낱말이 모두 들어간 현행 조문(법령 이름·조문 번호·본문). 조문 번호·제목에 들어 있으면 앞에 온다. "
            "q가 비면 조·별표마다 맨 앞 줄만(childCount: 그 아래 항·호·목 수, total은 조·별표 수, 법률·시행령·시행규칙·고시 순). kind: LAW(법률)·DECREE(시행령)·RULE(시행규칙)·NOTICE(고시). "
            "total은 전체 건수, items는 offset부터 limit건까지")  # fmt: skip
def search_laws(
    user: Lawyer,
    q: Annotated[str, Query(max_length=100)] = "",
    kind: Literal["LAW", "DECREE", "RULE", "NOTICE"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: DbSession = Depends(get_db),
):
    if not q.strip():
        heads, total = list_articles(db, kind, limit, offset)
        return {"items": [{**provision_view(p), "childCount": children} for p, children in heads], "total": total}
    rows, total = search_provisions(db, q, kind, limit, offset)
    return {"items": [provision_view(p) for p in rows], "total": total}


def row_view(p: LawProvision) -> dict:
    return {"provisionId": p.id, "ref": p.ref, "heading": p.heading, "text": p.text, "depth": p.depth, "groupId": p.group_id}


@router.get("/laws/{provisionId}/children", summary="조 펼치기",
            description="처음 화면에서 조·별표를 펼칠 때. 그 조문과 같은 조·별표(groupId)에서 뒤에 오는 항·호·목(문서 안 순서). 질의 1번")  # fmt: skip
def get_law_children(provisionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    head = select(LawProvision.group_id, LawProvision.seq).where(LawProvision.id == provisionId).subquery()
    rows = db.scalars(
        select(LawProvision).join(head, LawProvision.group_id == head.c.group_id).where(LawProvision.seq > head.c.seq).order_by(LawProvision.seq)
    ).all()
    return {"items": [row_view(r) for r in rows]}


@router.get("/laws/{provisionId}", summary="법령 원문 팝업 (LR-5)",
            description="고른 조문(provision)과 그 조문이 든 법령 문서 전체(rows, 문서 안 순서). "
            "화면은 rows로 같은 조·별표(groupId)와 목차를 만들고, 목차를 눌러도 다시 부르지 않는다 (터널 왕복을 줄이려고 질의 1번)")  # fmt: skip
def get_law(provisionId: str, user: Lawyer, db: DbSession = Depends(get_db)):
    # 보고서 근거는 별표 전체(부모 청크)일 수도 있다. 사본에는 별표의 행만 있으므로 그 별표의 첫 행을 고른다
    doc = select(LawProvision.document_id).where(or_(LawProvision.id == provisionId, LawProvision.group_id == provisionId)).limit(1).scalar_subquery()
    # 검색용 글(search_text)은 본문과 거의 같은 내용이라 가져오지 않는다 (DB에서 받는 양이 절반 가까이 준다)
    rows = db.scalars(
        select(LawProvision).options(defer(LawProvision.search_text, raiseload=True))
        .where(LawProvision.document_id == doc).order_by(LawProvision.seq)
    ).all()  # fmt: skip
    p = next((r for r in rows if r.id == provisionId), None) or next((r for r in rows if r.group_id == provisionId), None)
    if p is None:
        raise ApiError(404, "NOT_FOUND", "조문을 찾을 수 없습니다. 법령 사본이 새로 들어왔을 수 있으니 다시 검색해 주세요.")
    return {"provision": provision_view(p), "rows": [row_view(r) for r in rows]}
