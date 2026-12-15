"""근거 청크 → 원문 링크 (식약처 사례집 게시물, 국가법령정보센터 law.go.kr).

사례집·별표처럼 이미지로 된 원문은 OCR로 옮기면 글자가 깨질 수 있어, 화면에서는 원문 링크를 함께 보여 준다.

- 사례집 청크: 식약처 게시물의 첨부 PDF 바로 받기 주소 (누르면 PDF가 내려받아진다. 쪽 번호는 근거의 source.page)
- 해설서 청크: CASEBOOK_PAGES에 적은 게시물 (PDF 첨부가 있는 글)
- 식품안전나라 위반사례 청크: 그 처분 기록의 식품안전나라 상세 화면 (기록의 DSPSDTLS_SEQ = 화면의 seq)
- 건강기능식품 원료별 정보 청크: 식품안전나라 '건강기능식품 원료별 정보' 게시물 (파일 이름 앞 번호 = 게시물 번호)
- 별표 청크(`{doc}:B{NNN}`, 행 청크 포함): 원본 JSON의 NNN번째 별표 PDF 파일 링크 (그 판의 파일)
- 법령 조문 청크: https://www.law.go.kr/법령/{법령명}/제N조[의M] (현행 법령 화면)
- 행정규칙(고시) 조문 청크: https://www.law.go.kr/행정규칙/{행정규칙명} (조 단위 주소가 없어 문서 화면)

법령 링크는 data/data_parsing/law/ 아래 법령 원본 JSON에서만 만든다. 그 밖의 문서(해설서·과거 판 PDF 등)는 None.
별표 번호 ↔ 원본 순서 대응은 split_law_annexes.py와 같다(B001 = 별표단위 첫 항목).
링크를 못 만들면 None을 돌려줄 뿐 검색을 실패시키지 않는다.
"""
from __future__ import annotations

from functools import lru_cache
import json
import logging
from pathlib import Path
import re
from urllib.parse import quote

logger = logging.getLogger(__name__)

LAW_SITE = "https://www.law.go.kr"
LAW_DIR = "data/data_parsing/law/"
ANNEX_ID = re.compile(r":B(\d+)(?::|$)")
STATUTE_KINDS = frozenset({"법률", "대통령령", "총리령", "부령"})

# 사례집·해설서 원본 경로 → 원문 주소 (2026-12-14 확인: 게시물 첨부 PDF 이름·발간 시기가 원본과 같다)
# 사례집은 게시물 대신 첨부 PDF를 바로 내려받는 down.do 주소다 (2026-12-15 확인: PDF 첨부, 2022 판 file_seq=2는 ZIP)
CASE_DIR = "data/data_parsing/해설서, 사례/"
CASEBOOK_PAGES = {
    CASE_DIR + "20220406_온라인_식품·건강기능식품·의약외품·화장품_분야_부당광고_사례집-웹게시용(표지수정).json":
        "https://www.mfds.go.kr/brd/m_1060/down.do?brd_id=data0011&seq=14998&data_tp=A&file_seq=1",  # 2022-04, 약 22MB
    CASE_DIR + "합본_식품_등_온라인_부당광고_사례집.json":
        "https://www.mfds.go.kr/brd/m_218/down.do?brd_id=data0013&seq=33711&data_tp=A&file_seq=1",   # 2026-04, 약 5.7MB
    CASE_DIR + "230216_식품·의약품등의_온라인_자율관리_가이드라인.json":
        "https://www.mfds.go.kr/brd/m_1060/view.do?seq=15187",   # 민원인안내서, 2023-02-16 등록
    # 식약처 원 게시물(m_210 seq=14584)이 내려가 국립중앙도서관 정책정보포털 보관본(2020년 판, 원문 보기·다운로드)으로 연결
    CASE_DIR + "20210225_식품등_부당한_광고_판단기준_가이드라인(판단안내서)_수정.json":
        "https://policy.nl.go.kr/search/searchDetail.do?rec_key=SH2_PLC20200254277",
}

# 식품안전나라 행정처분 기록 → 처분 상세 화면 (2026-12-14 확인: seq=4640624가 같은 업체·처분일 기록을 연다)
ENFORCEMENT_PATH = CASE_DIR + "식품관련법 위반사례_식품안전나라.json"
ENFORCEMENT_DETAIL = "https://www.foodsafetykorea.go.kr/layer/administMeasureDetail.do?seq="


def _units(value) -> list[dict]:
    units = value.get("별표단위", []) if isinstance(value, dict) else []
    units = units if isinstance(units, list) else [units]
    return [u for u in units if isinstance(u, dict)]


def _annex_link(unit: dict) -> str | None:
    link = unit.get("별표서식PDF파일링크") or unit.get("별표서식파일링크")
    if not isinstance(link, str) or not link.strip():
        return None
    link = link.strip()
    if link.startswith("http://"):
        link = "https://" + link[len("http://"):]
    return link if link.startswith("https://") else LAW_SITE + "/" + link.lstrip("/")


def _page(kind: str, name: str, tail: str = "") -> str:
    compact = re.sub(r"\s+", "", name)                  # law.go.kr 주소는 띄어쓰기 없는 이름을 쓴다
    return f"{LAW_SITE}/{quote(kind)}/{quote(compact)}" + (f"/{quote(tail)}" if tail else "")


@lru_cache(maxsize=None)
def _document(path: str) -> tuple[str, str, tuple[str | None, ...]] | None:
    """원본 JSON → (종류 '법령'/'행정규칙', 이름, 별표 PDF 링크 목록). 법령 원본이 아니면 None."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("법령"), dict):
        law = data["법령"]
        name = (law.get("기본정보") or {}).get("법령명_한글")
        annexes = tuple(_annex_link(u) for u in _units(law.get("별표")))
        return ("법령", name, annexes) if isinstance(name, str) and name.strip() else None
    if isinstance(data.get("AdmRulService"), dict):
        rule = data["AdmRulService"]
        name = (rule.get("행정규칙기본정보") or {}).get("행정규칙명")
        annexes = tuple(_annex_link(u) for u in _units(rule.get("별표")))
        return ("행정규칙", name, annexes) if isinstance(name, str) and name.strip() else None
    doc = data.get("document")
    if isinstance(doc, dict) and doc.get("law_kind") in STATUTE_KINDS and isinstance(doc.get("title"), str):
        return ("법령", doc["title"], ())                 # PDF에서 옮긴 현행 법령: 별표 파일 링크는 없다
    return None


# 건강기능식품 원료별 정보 파일 → 식품안전나라 게시물 (2026-12-14 확인: 세 폴더 12건 제목 일치.
# 다섯 자리 번호의 옛 리포트 4건은 게시물이 열리지 않아 링크를 달지 않는다)
INGREDIENT_DIR = re.compile(r"^data/data_parsing/01_건강기능식품/원본 데이터/[^/]+/원료별정보/[^/]+/(\d{6,})_[^/]+$")
INGREDIENT_POST = ("https://www.foodsafetykorea.go.kr/portal/board/boardDetail.do"
                   "?menu_no=2660&menu_grp=MENU_NEW01&bbs_no=bbs987&ntctxt_no=")


def _enforcement_url(text) -> str | None:
    """청크 본문(처분 기록 JSON 한 줄)의 처분 상세 일련번호로 링크를 만든다."""
    try:
        seq = str(json.loads(text).get("DSPSDTLS_SEQ", "")).strip()
    except (TypeError, ValueError, AttributeError):
        return None
    return ENFORCEMENT_DETAIL + seq if seq.isdigit() else None


def source_url(chunk: dict, source_root: Path) -> str | None:
    """청크의 원문 링크. 만들 수 없으면 None."""
    path = chunk.get("source_path")
    if isinstance(path, str) and path in CASEBOOK_PAGES:
        return CASEBOOK_PAGES[path]
    if path == ENFORCEMENT_PATH:
        return _enforcement_url(chunk.get("text"))
    ingredient = INGREDIENT_DIR.match(path) if isinstance(path, str) else None
    if ingredient:
        return INGREDIENT_POST + ingredient.group(1)
    if not isinstance(path, str) or not path.startswith(LAW_DIR) or not path.endswith(".json"):
        return None
    try:
        doc = _document(str((Path(source_root) / path).resolve()))
    except (OSError, ValueError):
        logger.warning("source link unavailable", extra={"source_path": path})
        return None
    if doc is None:
        return None
    kind, name, annexes = doc
    found = ANNEX_ID.search(str(chunk.get("chunk_id", "")))
    if found and chunk.get("chunk_type") in ("appendix", "table"):
        idx = int(found.group(1)) - 1
        link = annexes[idx] if 0 <= idx < len(annexes) else None
        return link or _page(kind, name)
    article = chunk.get("article")
    if kind == "법령" and isinstance(article, int) and article > 0:
        sub = chunk.get("article_sub")
        return _page(kind, name, f"제{article}조" + (f"의{sub}" if isinstance(sub, int) and sub > 0 else ""))
    return _page(kind, name)
