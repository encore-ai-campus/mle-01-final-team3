"""근거 원문 PDF를 받아 해당 쪽으로 열 수 있게 돌려준다.

POST /source-pdf  {url, text?, page?}

법령 별표 PDF(law.go.kr)와 사례집 PDF(mfds.go.kr)는 내려받기로만 열려서 주소 끝에 #page=N을 붙여도 쪽 이동이 안 된다.
그래서 서버가 PDF를 대신 받아 오고, 프론트가 그 파일을 브라우저 PDF 보기로 열면서 #page=N을 붙인다.

- 쪽 번호: page가 오면 그대로 쓴다(사례집). 없으면 text(근거 조항 본문)를 PDF 각 쪽 글자에서 찾아 가장 많이 겹치는 쪽.
  찾지 못하면 쪽 없이 돌려준다(첫 쪽부터 열린다).
- 응답: PDF 본문 + X-Source-Page 헤더(쪽 번호, 못 찾으면 빈 값).
- 남의 서버 주소를 마음대로 부르지 못하게 https와 허용한 정부 사이트만 받는다.
"""

import re
from collections import OrderedDict
from io import BytesIO
from threading import Lock
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.deps import CurrentUser
from app.core.errors import ApiError

router = APIRouter()

ALLOWED_HOSTS = frozenset({"www.law.go.kr", "law.go.kr", "www.mfds.go.kr", "mfds.go.kr"})
MAX_BYTES = 40 * 1024 * 1024   # 사례집 PDF가 약 22MB
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
CACHE_SIZE = 16
SHINGLE = 12                   # 조항 본문을 이 길이 조각으로 잘라 쪽마다 몇 조각이 들어 있는지 센다
STEP = 6
HEAD_PIECES = 8              # 본문 앞 약 60자
MAX_TEXT = 2000

_cache: "OrderedDict[str, tuple[bytes, list[str] | None]]" = OrderedDict()
_lock = Lock()


class SourcePdfRequest(BaseModel):
    url: str = Field(max_length=2000)
    text: str | None = Field(default=None, max_length=MAX_TEXT)
    page: int | None = Field(default=None, ge=1)


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and (parts.hostname or "").lower() in ALLOWED_HOSTS


def _normalize(text: str) -> str:
    """띄어쓰기·기호·줄바꿈 차이를 없애려고 한글·영문·숫자만 남긴다."""
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text)


def _fetch(url: str) -> bytes:
    with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
        with client.stream("GET", url) as response:
            if not _allowed(str(response.url)):
                raise ApiError(400, "SOURCE_NOT_ALLOWED", "허용하지 않은 원문 주소입니다.")
            if response.status_code != 200:
                raise ApiError(502, "SOURCE_UNAVAILABLE", "원문 PDF를 받지 못했습니다.", retryable=True)
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ApiError(502, "SOURCE_TOO_LARGE", "원문 PDF가 너무 큽니다.")
                chunks.append(chunk)
    body = b"".join(chunks)
    if not body.startswith(b"%PDF"):
        raise ApiError(502, "SOURCE_NOT_PDF", "원문이 PDF 파일이 아닙니다.")
    return body


def _pages_text(body: bytes) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(body))
    texts = []
    for page in reader.pages:
        try:
            texts.append(_normalize(page.extract_text() or ""))
        except Exception:  # noqa: BLE001 - 한 쪽을 못 읽어도 나머지 쪽으로 찾는다
            texts.append("")
    return texts


def find_page(pages: list[str], text: str) -> int | None:
    """조항 본문 조각이 가장 많이 들어 있는 쪽(1부터). 한 조각도 없으면 None."""
    needle = _normalize(text)
    if len(needle) < 4:
        return None
    if len(needle) <= SHINGLE:
        pieces = [needle]
    else:
        pieces = [needle[i:i + SHINGLE] for i in range(0, len(needle) - SHINGLE + 1, STEP)]
    # 조항이 시작하는 쪽으로 가야 하므로 본문 앞부분 조각으로 먼저 찾는다 (긴 별표는 여러 쪽에 걸친다)
    for group in (pieces[:HEAD_PIECES], pieces):
        best, best_score = None, 0
        for index, page in enumerate(pages):
            score = sum(1 for piece in group if piece in page)
            if score > best_score:
                best, best_score = index + 1, score
        if best is not None:
            return best
    return None


def _load(url: str, need_text: bool) -> tuple[bytes, list[str] | None]:
    with _lock:
        cached = _cache.get(url)
        if cached is not None:
            _cache.move_to_end(url)
    if cached is None:
        cached = (_fetch(url), None)
    body, pages = cached
    if need_text and pages is None:
        try:
            pages = _pages_text(body)
        except Exception:  # noqa: BLE001 - 글자를 못 읽는 PDF는 쪽 없이 연다
            pages = []
    with _lock:
        _cache[url] = (body, pages)
        _cache.move_to_end(url)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return body, pages


@router.post("/source-pdf")
def source_pdf(payload: SourcePdfRequest, user: CurrentUser) -> Response:
    if not _allowed(payload.url):
        raise ApiError(400, "SOURCE_NOT_ALLOWED", "허용하지 않은 원문 주소입니다.")
    need_text = payload.page is None and bool(payload.text)
    try:
        body, pages = _load(payload.url, need_text)
    except httpx.HTTPError as exc:
        raise ApiError(502, "SOURCE_UNAVAILABLE", "원문 PDF를 받지 못했습니다.", retryable=True) from exc
    page = payload.page or (find_page(pages or [], payload.text or "") if need_text else None)
    return Response(content=body, media_type="application/pdf",
                    headers={"X-Source-Page": str(page or ""), "Content-Disposition": "inline",
                             "Cache-Control": "private, max-age=3600"})
