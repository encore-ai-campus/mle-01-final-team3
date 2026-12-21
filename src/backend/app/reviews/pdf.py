"""[PDF 저장]. 설계서 5장 '알림·마이페이지·PDF' (M-20·LG-16).

GET /reviews/{reviewId}/report.pdf                 마케팅: 그 검토 건의 최신 보고서 (팀 공유라 다른 작성자 것도 가능)
GET /legal-submissions/{submissionId}/report.pdf   법무: 요청 시점에 고정된 보고서 (팀 전원 가능)

한글은 reportlab 내장 CID 글꼴(HYGothic-Medium)로 쓴다. 글꼴 파일을 따로 두지 않는다.
파일 이름은 Content-Disposition에 담는다 (CORS expose_headers에 들어 있어 프론트가 읽을 수 있다).
"""

import re
from io import BytesIO
from urllib.parse import quote
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.deps import Lawyer, Marketer, get_db
from app.core.errors import ApiError
from app.core.times import to_kst
from app.models import LegalSubmission, Report, Review, ReviewRunEvent, User
from app.agent.run_events import event_view
from app.reviews.report_trace import annex_place, clean_law_text, pretty_label, readable_reason, trace_sections
from app.reviews.state import current_report, get_review_or_404, report_of_version

router = APIRouter()

FONT = "HYGothic-Medium"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))

CATEGORY = {"HEALTH_FUNCTIONAL_FOOD": "건강기능식품", "GENERAL_FOOD": "일반식품", "CHILDREN_PREFERRED_FOOD": "어린이기호식품"}
CHANNEL = {"DETAIL_PAGE": "상세페이지", "SNS": "SNS", "BANNER": "배너"}
DECISION = {"SUITABLE": "적합", "UNSUITABLE": "부적합"}
LEGAL_STATUS = {"PENDING": "검토 대기", "IN_REVIEW": "검토 중", "OPINION_SENT": "검토 의견 전송"}

_BASE = ParagraphStyle("base", fontName=FONT, fontSize=10, leading=15, wordWrap="CJK")
H1 = ParagraphStyle("h1", parent=_BASE, fontSize=16, leading=22, spaceAfter=4)
H2 = ParagraphStyle("h2", parent=_BASE, fontSize=12, leading=18, spaceBefore=10, spaceAfter=4)
BODY = _BASE
SMALL = ParagraphStyle("small", parent=_BASE, fontSize=9, leading=13, textColor="#444444")


def _p(text: str | None, style: ParagraphStyle = BODY) -> Paragraph:
    """사용자·AI가 쓴 글은 태그로 해석되지 않게 escape하고, 줄바꿈은 그대로 둔다."""
    return Paragraph(escape(text or "-").replace("\n", "<br/>"), style)


def _when(dt) -> str:
    return to_kst(dt).strftime("%Y-%m-%d %H:%M") if dt else "-"


def _info_table(rows: list[tuple[str, str]]) -> Table:
    table = Table([[_p(k, SMALL), _p(v)] for k, v in rows], colWidths=[32 * mm, None])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, "#DDDDDD"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))  # fmt: skip
    return table


def build_pdf(review: Review, report: Report, author: User | None, legal: LegalSubmission | None,
              trace_events: list[dict] | None = None) -> bytes:
    """보고서 1개를 PDF로. legal은 이 보고서로 한 법무 요청(없으면 None)."""
    story = [
        _p(f"{review.title} 검토 보고서", H1),
        _p(f"{report.version}차 심의 · v{report.version} · AI 판정 {DECISION.get(report.decision, report.decision)}", SMALL),
        Spacer(1, 4 * mm),
        _info_table([
            ("제품 분류", CATEGORY.get(review.product_category, review.product_category)),
            ("게시 채널", CHANNEL.get(review.channel, review.channel)),
            ("주요 원료", ", ".join(review.main_ingredients or []) or "-"),
            ("작성자", author.name if author else "-"),
            ("검토 요청", _when(review.created_at)),
            ("보고서 작성", _when(report.created_at)),
        ]),  # fmt: skip
        _p("검토한 광고 문구", H2),
        _p(report.reviewed_text),
        _p("검토 요약", H2),
        _p(readable_reason(report.summary or "", [s for f in report.findings or [] for s in (f.get("sources") or [])])),
        _p("문장별 판정", H2),
    ]
    for i, f in enumerate(report.findings, 1):
        head = f"{i}. [{DECISION.get(f.get('decision'), f.get('decision'))}] {f.get('text', '')}"
        story.append(_p(head))
        lines = [("판단 근거", readable_reason(f.get("rationale") or "", f.get("sources") or []))]
        if f.get("violationCode"):
            lines.append(("위반 유형", f"별표 1 {f['violationCode']}"))
        for s in f.get("sources") or []:
            # 화면 근거 칸과 같은 순서: 문서 이름 → 위치·시행일 한 줄 → 조문 내용 (같은 위치는 한 번만)
            ref = annex_place(s.get("chunkId") or "") or pretty_label(s.get("reference") or "")
            span = "" if annex_place(s.get("chunkId") or "") else pretty_label(s.get("sourceSpan") or "")
            meta = [ref, span if span and span != ref else "",
                    f"{s['sourcePage']}쪽" if s.get("sourcePage") is not None and not ref.endswith("쪽") else "",
                    f"고시 {s['noticeNo']}" if s.get("noticeNo") else "",
                    f"시행 {s['effectiveDate']}" if s.get("effectiveDate") else "",
                    f"버전 {s['documentVersion']}" if s.get("documentVersion") else ""]
            src = s.get("title", "") + "\n" + " · ".join(m for m in meta if m)
            if s.get("lawText"):
                src += f"\n{clean_law_text(s['lawText'])}"
            lines.append(("근거", src))
        for c in f.get("referenceCases") or []:
            # 쪽 번호: 검색이 넘겨준 sourcePage를 먼저, 없으면 사례 번호(caseRef)의 :PG에서 찾는다
            m = re.search(r":PG(\d+)(?::|$)", c.get("caseRef") or "")
            page_no = c.get("sourcePage") or (int(m.group(1)) if m else None)
            where = f" {page_no}쪽" if page_no else ""
            url = c.get("url") or ""
            summary = c.get("summary") or ""
            words = [w for w in summary.split("\n") if w.strip()]
            # 이미지 쪽을 글자로 읽어 한두 단어씩 끊긴 글은 싣지 않고 원문 위치만 안내 (화면 isBrokenOcr와 같은 기준)
            if len(words) >= 12 and sum(len(w.strip()) for w in words) / len(words) <= 6:
                # 팀 결정 12/14: 깨진 글은 싣지 않고 원문 PDF 링크만
                # 사례집 링크는 식약처 게시글이라 쪽 이동(#page)이 안 된다 → 쪽 번호를 글자로 (화면 "원문 보기 (45쪽)"과 같음)
                summary = f"원문 보기{f' ({page_no}쪽)' if page_no else ''}: {url}" if url else f"이미지로 된 쪽이라 원문 PDF{where}에서 확인해 주세요."
            elif url:
                summary += f"\n원문: {url}"  # 쪽 번호는 제목 옆(where)에 이미 있다
            lines.append(("참고 사례", f"{c.get('title', '')}{where}: {summary}"))
        if f.get("alternativeText"):
            lines.append(("대안 문구 예시", f["alternativeText"]))
        story += [_info_table(lines), Spacer(1, 3 * mm)]
    story += [_p("개선 의견", H2), _p(report.improvement_note)]
    if legal is not None:
        story += [
            _p("법무 검토", H2),
            _info_table([
                ("처리 상태", LEGAL_STATUS.get(legal.status, legal.status)),
                ("요청 시각", _when(legal.sent_at)),
                ("의견 전송", _when(legal.decided_at)),
                ("검토 의견", legal.reason or "-"),
            ]),  # fmt: skip
        ]

    if trace_events is not None:
        story += [_p("AI 탐색 과정", H2), _p(
            "조문 탐색 그래프는 화면에서 확인할 수 있습니다. 근거 검토표에는 최종 채택한 근거만 적었습니다. [판정 인용]은 AI가 판정에 인용한 근거, [직접 검색]은 광고 문구로 찾은 근거, [연결 조문]은 채택 조문에서 이어 확인한 조문입니다. 검토 과정에서 연달아 나온 같은 종류 기록은 건수로 묶었습니다.", SMALL)]
        if not trace_events:
            story.append(_p("이 보고서에 저장된 진행 기록이 없습니다."))
        else:
            for heading, lines in trace_sections(trace_events):
                story.append(_p(heading, H2))
                for line in lines or ["저장된 항목이 없습니다."]:
                    story += [_p(line), Spacer(1, 2 * mm)]

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
        title=f"{review.title} 검토 보고서",
    )  # fmt: skip
    doc.build(story)
    return buf.getvalue()


def pdf_response(content: bytes, filename: str) -> Response:
    # 한글 파일 이름은 RFC 5987 형식(filename*)으로, 옛 브라우저용 filename은 영문으로
    disposition = f"attachment; filename=\"report.pdf\"; filename*=UTF-8''{quote(filename)}"
    return Response(content, media_type="application/pdf", headers={"Content-Disposition": disposition})


def legal_of_report(db: DbSession, report: Report) -> LegalSubmission | None:
    """이 보고서로 한 법무 요청 (보고서 1건에 최대 1개)."""
    return db.scalars(select(LegalSubmission).where(LegalSubmission.report_run_id == report.run_id)).first()


@router.get(
    "/reviews/{reviewId}/report.pdf",
    summary="[PDF 저장] 마케팅 (M-20)",
    description="그 검토 건의 최신 보고서를 PDF로. version을 주면 그 버전. 팀 공유라 다른 작성자 것도 받을 수 있다. 보고서가 없으면 404",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def review_pdf(reviewId: str, user: Marketer, version: int | None = None, db: DbSession = Depends(get_db)):
    review = get_review_or_404(db, reviewId)
    report = current_report(db, review.id) if version is None else report_of_version(db, review.id, version)
    if report is None:
        raise ApiError(404, "NOT_FOUND", "아직 보고서가 없습니다." if version is None else "그 버전의 보고서를 찾을 수 없습니다.")
    legal = legal_of_report(db, report)
    author = db.get(User, review.author_id) if review.author_id else None
    content = build_pdf(review, report, author, legal)
    return pdf_response(content, f"{review.title} 검토 보고서 v{report.version}.pdf")


@router.get(
    "/legal-submissions/{submissionId}/report.pdf",
    summary="[PDF 저장] 법무 (LG-16)",
    description="요청 시점에 고정된 보고서와 법무 상태·검토 의견을 PDF로. version을 주면 그 이전 버전(요청받은 버전까지). 법무팀 전원 가능",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def submission_pdf(submissionId: str, user: Lawyer, version: int | None = None, db: DbSession = Depends(get_db)):
    sub = db.get(LegalSubmission, submissionId)
    if sub is None:
        raise ApiError(404, "NOT_FOUND", "보고서를 찾을 수 없습니다.")
    review = db.get(Review, sub.review_id)
    report = db.get(Report, sub.report_run_id)
    if version is not None and version != report.version:
        old = report_of_version(db, sub.review_id, version) if version < report.version else None
        if old is None:
            raise ApiError(404, "NOT_FOUND", "그 버전의 보고서를 찾을 수 없습니다.")
        report = old
    author = db.get(User, sub.sender_id) if sub.sender_id else None
    events = db.scalars(select(ReviewRunEvent).where(
        ReviewRunEvent.run_id == report.run_id
    ).order_by(ReviewRunEvent.seq)).all()
    content = build_pdf(review, report, author, legal_of_report(db, report), [event_view(event) for event in events])
    return pdf_response(content, f"{review.title} 검토 보고서 v{report.version}.pdf")
