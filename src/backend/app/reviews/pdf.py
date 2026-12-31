"""[PDF 저장]. 설계서 5장 '알림·마이페이지·PDF' (M-20·LG-16).

GET /reviews/{reviewId}/report.pdf                 마케팅: 그 검토 건의 최신 보고서 (팀 공유라 다른 작성자 것도 가능)
GET /legal-submissions/{submissionId}/report.pdf   법무: 요청 시점에 고정된 보고서 (팀 전원 가능)

한글은 reportlab 내장 CID 글꼴(HYGothic-Medium)로 쓴다. 글꼴 파일을 따로 두지 않는다.
파일 이름은 Content-Disposition에 담는다 (CORS expose_headers에 들어 있어 프론트가 읽을 수 있다).
"""

import re
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.deps import Lawyer, Marketer, get_db
from app.core.errors import ApiError
from app.core.security import utcnow
from app.core.times import to_kst
from app.models import LegalSubmission, Report, Review, ReviewRunEvent, User
from app.agent.run_events import event_view
from app.reviews.report_trace import CANDIDATES_HEADING, CANDIDATES_NOTE, VIOLATION_NAMES, annex_place, clean_law_text, pretty_label, readable_reason, trace_sections
from app.reviews.state import current_report, get_review_or_404, report_of_version

router = APIRouter()

# 글꼴: 화면과 같은 Noto Sans KR(본문 Regular · 제목 Bold, SIL OFL 1.1, fonts/OFL.txt). 12/23 노션 문서 모양에 맞춰 넣음.
# 가변 글꼴(Google Fonts)에서 굵기 400·700만 잘라 낸 파일이다. 파일이 없으면 reportlab 내장 CID 글꼴로 대신한다
FONT_DIR = Path(__file__).with_name("fonts")
if (FONT_DIR / "NotoSansKR-Regular.ttf").exists() and (FONT_DIR / "NotoSansKR-Bold.ttf").exists():
    FONT, FONT_BOLD = "NotoSansKR", "NotoSansKR-Bold"
    pdfmetrics.registerFont(TTFont(FONT, str(FONT_DIR / "NotoSansKR-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_DIR / "NotoSansKR-Bold.ttf")))
    pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD, italic=FONT, boldItalic=FONT_BOLD)
else:
    FONT = FONT_BOLD = "HYGothic-Medium"
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))

CATEGORY = {"HEALTH_FUNCTIONAL_FOOD": "건강기능식품", "GENERAL_FOOD": "일반식품", "CHILDREN_PREFERRED_FOOD": "어린이기호식품"}
CHANNEL = {"DETAIL_PAGE": "상세페이지", "SNS": "SNS", "BANNER": "배너"}
DECISION = {"SUITABLE": "적합", "UNSUITABLE": "부적합"}
LEGAL_STATUS = {"PENDING": "검토 대기", "IN_REVIEW": "검토 중", "OPINION_SENT": "검토 의견 전송"}

# 노션 문서를 PDF로 내보낸 모양 (12/23 사용자 요청): 큰 제목 · 회색 속성 줄 · 소제목 · 글머리표 · 인용 · 회색 상자.
# 표 칸선은 쓰지 않고 여백과 글자 크기로 구분한다
INK, MUTED, LINE, BOX = "#37352F", "#787774", "#E9E9E7", "#F1F1EF"
_BASE = ParagraphStyle("base", fontName=FONT, fontSize=10, leading=16, wordWrap="CJK", textColor=INK)
TITLE = ParagraphStyle("title", parent=_BASE, fontName=FONT_BOLD, fontSize=22, leading=30, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=_BASE, fontName=FONT_BOLD, fontSize=14, leading=20, spaceBefore=14, spaceAfter=6)
H3 = ParagraphStyle("h3", parent=_BASE, fontName=FONT_BOLD, fontSize=11.5, leading=17, spaceBefore=10, spaceAfter=3)
BODY = _BASE
SMALL = ParagraphStyle("small", parent=_BASE, fontSize=9, leading=14, textColor=MUTED)
PROP_KEY = ParagraphStyle("prop_key", parent=_BASE, fontSize=9.5, leading=15, textColor=MUTED)
PROP_VAL = ParagraphStyle("prop_val", parent=_BASE, fontSize=9.5, leading=15)


def _safe(text: str | None) -> str:
    """태그로 해석되지 않게 escape하고 줄바꿈은 그대로 둔다. 내장 CID 글꼴로 대신할 때는 가운뎃점(·)이 깨져 한글 가운뎃점(ㆍ)으로."""
    out = escape(text or "-").replace("\n", "<br/>")
    return out.replace("·", "ㆍ") if FONT == "HYGothic-Medium" else out


def _p(text: str | None, style: ParagraphStyle = BODY) -> Paragraph:
    """사용자·AI가 쓴 글."""
    return Paragraph(_safe(text), style)


def _when(dt) -> str:
    return to_kst(dt).strftime("%Y-%m-%d %H:%M") if dt else "-"


def _properties(rows: list[tuple[str, str]]) -> Table:
    """노션 페이지 속성 줄: 회색 이름 · 값, 칸선 없음."""
    table = Table([[_p(k, PROP_KEY), _p(v, PROP_VAL)] for k, v in rows], colWidths=[30 * mm, None])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))  # fmt: skip
    return table


def _quote(text: str | None) -> Table:
    """인용 블록: 왼쪽 굵은 선."""
    table = Table([[_p(text)]], colWidths=["100%"])
    table.setStyle(TableStyle([
        ("LINEBEFORE", (0, 0), (0, -1), 2.5, INK),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))  # fmt: skip
    return table


def _bullets(items: list, *, nested: bool = False) -> ListFlowable:
    """글머리표 목록. 항목은 글이나 Flowable(목록 안 목록 등) 묶음."""
    flow = [ListItem(item if not isinstance(item, str) else _p(item), leftIndent=14, value="◦" if nested else "•") for item in items]
    return ListFlowable(flow, bulletType="bullet", start="◦" if nested else "•", leftIndent=14, bulletFontName=FONT, bulletFontSize=8 if nested else 9, bulletColor=INK)


def _divider() -> HRFlowable:
    return HRFlowable(width="100%", thickness=0.6, color=LINE, spaceBefore=10, spaceAfter=4)


def _source_lines(s: dict) -> list:
    """근거 하나: 문서 이름 → 위치·시행일 한 줄 → 조문 내용 (화면 근거 칸과 같은 순서, 같은 위치는 한 번만)."""
    ref = annex_place(s.get("chunkId") or "") or pretty_label(s.get("reference") or "")
    span = "" if annex_place(s.get("chunkId") or "") else pretty_label(s.get("sourceSpan") or "")
    meta = [ref, span if span and span != ref else "",
            f"{s['sourcePage']}쪽" if s.get("sourcePage") is not None and not ref.endswith("쪽") else "",
            f"고시 {s['noticeNo']}" if s.get("noticeNo") else "",
            f"시행 {s['effectiveDate']}" if s.get("effectiveDate") else "",
            f"버전 {s['documentVersion']}" if s.get("documentVersion") else ""]  # fmt: skip
    # 12/31: 정보는 구분점(·) 대신 쉼표로. 조문 글은 원문 추출 때 생긴 줄바꿈을 이어 붙인다 (좁은 칸에 들여쓰기가 남던 것)
    parts = [_p(s.get("title", "")), _p(", ".join(m for m in meta if m), SMALL)]
    if s.get("lawText"):
        parts.append(_p(_one_line(clean_law_text(s["lawText"])), SMALL))
    return parts


_ITEM_START = re.compile(r"^(?:\d+\.|[가-하]\.|[①-⑳]|[-•ㆍ]|\(\d+\))")


def _one_line(text: str) -> str:
    """원문 표 칸에서 단어 중간에 끊긴 줄("광\n  고:")은 붙이고, 다음 줄이 항목 번호(가. 1. ①)로 시작하면 띄운다 (화면 joinWrappedLines와 같음)."""
    lines = [line.strip() for line in text.split("\n")]
    out = ""
    for line in lines:
        if not line:
            continue
        out = line if not out else out + (" " if _ITEM_START.match(line) else "") + line
    return re.sub(r" {2,}", " ", out).strip()


def _without_copy(reason: str, copy: str) -> str:
    """판단 근거 맨 앞의 「광고 문구 전체」: 는 바로 위 '검토한 광고 문구'와 같아서 뗀다 (화면 withoutCopyPrefix와 같음)."""
    m = re.match(r"^\s*「([^」]*)」\s*[:：]?\s*", reason)
    return reason[m.end():] if m and m.group(1).strip() == (copy or "").strip() and reason[m.end():].strip() else reason


def _link(label: str, url: str) -> str:
    return f'<link href="{escape(url, {chr(34): "&quot;"})}" color="#1F4E8C"><u>{escape(label)}</u></link>'


# 사례집 장 제목 → 위반 유형 (화면 EvidenceCard.tsx HEADING_TYPES와 같은 목록·순서)
_HEADING_TYPES = [("6", "비방"), ("1", "질병"), ("2", "의약품"), ("3", "건강기능식품"), ("5", "기만"), ("4", "거짓|과장"), ("7", "비교"), ("8", "사행|음란")]


def _same_type_cases(finding: dict) -> list[dict]:
    """위반 유형이 다른 장의 사례는 뺀다 (화면 otherTypeCase와 같음). 장 제목이 없거나 유형을 모르면 그대로 둔다."""
    ho = re.match(r"(\d+)(?:-|$)", finding.get("violationCode") or "")

    def other(case: dict) -> bool:
        text = re.sub(r"\s*-\s*\d+\s*-\s*$", "", case.get("summary") or "").strip()
        first = next((part.strip() for part in re.split(r"[○◯●•]", text) if part.strip()), "")
        if not ho or not re.match(r"\d+\.\s", first):
            return False
        kind = next((code for code, words in _HEADING_TYPES if re.search(words, first)), None)
        return kind is not None and kind != ho[1]

    return [case for case in finding.get("referenceCases") or [] if not other(case)]


def _cases(cases: list[dict]) -> list:
    """비슷한 사례: 같은 문서는 한 줄로 묶고 쪽마다 [원문 보기] 링크 (긴 주소는 글자로 싣지 않는다, 화면 사례 칸과 같음)."""
    groups: dict[str, list[dict]] = {}
    for c in cases:
        groups.setdefault(c.get("title", "") or "사례", []).append(c)
    out = []
    for title, items in groups.items():
        lines = []
        for c in items:
            m = re.search(r":PG(\d+)(?::|$)", c.get("caseRef") or "")
            page = c.get("sourcePage") or (int(m.group(1)) if m else None)
            summary = c.get("summary") or ""
            words = [w for w in summary.split("\n") if w.strip()]
            broken = len(words) >= 12 and sum(len(w.strip()) for w in words) / len(words) <= 6  # 이미지 쪽을 읽은 깨진 글
            head = f"{page}쪽" if page else ""
            body = "" if broken else _one_line(summary)
            url = c.get("url") or ""
            tail = _link("원문 보기", url) if url else ("이미지로 된 쪽이라 원문 PDF에서 확인해 주세요." if broken else "")
            text = escape(" ".join(x for x in (head, body) if x))
            lines.append(Paragraph(" ".join(x for x in (text, tail) if x), SMALL))
        out.append([_p(title), *lines])
    return out


def _glance(report: Report) -> list:
    """마케팅 부적합 보고서의 '한눈에 보기' (12/31 B안, 화면 ReportGlance와 같은 항목). 여러 개는 줄을 나눠 쓴다."""
    findings = report.findings or []
    codes = list(dict.fromkeys(f["violationCode"] for f in findings if f.get("violationCode")))
    laws = list(dict.fromkeys(
        f"「{s.get('title', '')}」 {annex_place(s.get('chunkId') or '') or pretty_label(s.get('reference') or '')}".strip()
        for f in findings for s in (f.get("sources") or [])))
    cases = list(dict.fromkeys(c.get("title", "") for f in findings for c in _same_type_cases(f) if c.get("title")))
    flags = [flag.get("message", "") for flag in (report.legal_check_flags or []) if isinstance(flag, dict)]
    rows = [("위반 유형", "\n".join(f"위반 유형 {code} {VIOLATION_NAMES.get(code, '')}".strip() for code in codes))] if codes else []
    rows += [("근거 법령", "\n".join(laws))] if laws else []
    rows += [("비슷한 사례", "\n".join(cases) + "\n(검색으로 찾은 사례로, 판정 근거는 아닙니다)")] if cases else []
    rows.append(("법무 검토", "필요\n" + "\n".join(flags) if flags else "필요 없음"))
    return [_p("한눈에 보기", H2), _properties(rows)]


def build_pdf(review: Review, report: Report, author: User | None, legal: LegalSubmission | None,
              trace_events: list[dict] | None = None, *, marketing: bool = False) -> bytes:
    """보고서 1개를 PDF로 (노션 문서 모양). legal은 이 보고서로 한 법무 요청(없으면 None).
    12/31: '검토 요약'(판단 근거와 같은 글)은 뺀다. marketing이면 부적합 보고서에 '한눈에 보기'를 넣는다 (화면 B안과 같음)."""
    story = [
        _p(f"{review.title} 검토 보고서", TITLE),
        _properties([
            ("AI 판정", f"{DECISION.get(report.decision, report.decision)} ({report.version}차 심의, v{report.version})"),
            ("제품 분류", CATEGORY.get(review.product_category, review.product_category)),
            ("게시 채널", CHANNEL.get(review.channel, review.channel)),
            ("원재료", ", ".join(review.main_ingredients or []) or "-"),
            *([("내용량", review.net_weight)] if review.net_weight else []),  # 입력했을 때만
            *([("소비기한", review.shelf_life)] if review.shelf_life else []),
            ("작성자", author.name if author else "-"),
            ("검토 요청", _when(review.created_at)),
            ("보고서 작성", _when(report.created_at)),
        ]),  # fmt: skip
        _divider(),
        _p("검토한 광고 문구", H2),
        _quote(report.reviewed_text),
        *(_glance(report) if marketing and report.decision == "UNSUITABLE" and report.findings else []),
        # 12/31: 화면 보고서와 같은 구성. 판정은 맨 위 'AI 판정'에 있고, 문장이 하나면 광고 문구를 다시 쓰지 않는다
        _p("판단 근거 및 개선 의견", H2),
    ]
    if report.improvement_note:
        story.append(_p(report.improvement_note))
    findings = report.findings or []
    for i, f in enumerate(findings, 1):
        if len(findings) > 1:
            story.append(_p(f"{i}. {f.get('text', '')}", H3))
        if f.get("violationCode") and not (marketing and report.decision == "UNSUITABLE"):  # 마케팅 부적합은 한눈에 보기에 있다
            code = f["violationCode"]
            story.append(_p(f"위반 유형 {code} {VIOLATION_NAMES.get(code, '')}".strip(), SMALL))
        story.append(_p(_without_copy(readable_reason(f.get("rationale") or "", f.get("sources") or []), report.reviewed_text)))
        if f.get("sources"):
            story += [_p("근거 법령", H3), _bullets([_source_lines(s) for s in f["sources"]])]
        if f.get("referenceCases"):
            cases = _same_type_cases(f)
            story += [_p("비슷한 사례", H3), *([_p("검색으로 찾은 사례로, 판정 근거는 아닙니다.", SMALL), _bullets(_cases(cases))]
                                          if cases else [_p("같은 위반 유형의 사례가 없습니다.", SMALL)])]
        if f.get("alternativeText"):
            story += [_p("대안 문구 예시", H3), _p(f["alternativeText"])]
    if not findings and not report.improvement_note:
        story.append(_p("연결된 AI 근거가 없습니다.", SMALL))
    if legal is not None:
        story += [
            _divider(),
            _p("법무 검토", H2),
            _properties([
                ("처리 상태", LEGAL_STATUS.get(legal.status, legal.status)),
                ("요청 시각", _when(legal.sent_at)),
                ("의견 전송", _when(legal.decided_at)),
            ]),  # fmt: skip
            Spacer(1, 2 * mm),
            _quote(legal.reason or "-"),
        ]

    if trace_events is not None:
        story += [_divider(), _p("AI 탐색 과정", H2), _p(
            "조문 탐색 그래프는 화면에서 확인할 수 있습니다. 근거 검토표에는 최종 채택한 근거만 적었습니다. [판정 인용]은 AI가 판정에 인용한 근거, [직접 검색]은 광고 문구로 찾은 근거, [연결 조문]은 채택 조문에서 이어 확인한 조문입니다. 검토 과정에서 연달아 나온 같은 종류 기록은 건수로 묶었습니다.", SMALL)]
        if not trace_events:
            story.append(_p("이 보고서에 저장된 진행 기록이 없습니다."))
        else:
            for heading, lines in trace_sections(trace_events):
                story.append(_p(heading, H3))
                if heading == CANDIDATES_HEADING:
                    # 12/31: 건수만 있어 "AI가 본 조항"으로 오해하지 않게. 실제로 하나씩 본 조문은 '조문 검토'에 있다
                    story.append(_p(CANDIDATES_NOTE, SMALL))
                story.append(_bullets(lines or ["저장된 항목이 없습니다."]))

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm, topMargin=22 * mm, bottomMargin=20 * mm,
        title=f"{review.title} 검토 보고서",
    )  # fmt: skip
    doc.build(story)
    return buf.getvalue()


def report_filename(title: str, version: int, legal: bool = False) -> str:
    """제품명_AI심의보고서_v2_20261223.pdf · 법무는 제품명_법무검토보고서_… (12/23). 날짜는 내려받은 날(한국 시간).
    파일 이름에 못 쓰는 글자는 _로. 화면 reportFormat.ts의 reportFilename과 같은 형식"""
    name = re.sub(r'[\\/:*?"<>|]', "_", " ".join(title.split())) or "보고서"
    return f"{name}_{'법무검토보고서' if legal else 'AI심의보고서'}_v{version}_{to_kst(utcnow()).strftime('%Y%m%d')}.pdf"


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
    content = build_pdf(review, report, author, legal, marketing=True)
    return pdf_response(content, report_filename(review.title, report.version))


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
    return pdf_response(content, report_filename(review.title, report.version, legal=True))
