"""자료실 법령 원문: 공유 DB 사본 넣기(지문 비교)와 검색.

원본은 Agent가 읽는 파일 3개다 (모두 프로젝트 최상위 data/ 아래).
- data_chunking/text_chunks.jsonl  조문 청크 (git에 올리지 않는 큰 파일)
- document_registry.csv            문서 ID → 법령 이름
- document_status.csv              문서 ID → 현행 여부

세 파일과 적재 방식 버전(FORMAT_VERSION)을 합친 지문(sha256)을 law_imports에 적어 두고, 지문이 다를 때만 law_provisions를 통째로 바꾼다.
백엔드를 켤 때 한 번 확인하고(main.py), 손으로 돌릴 때는 `uv run python -m app.cli load-laws`.
바꾸는 동안에도 검색은 예전 사본을 본다 (한 트랜잭션으로 지우고 넣는다).
"""

import csv
import hashlib
import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import case, delete, func, insert, or_, select, text
from sqlalchemy.orm import Session as DbSession

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import utcnow
from app.models import LawImport, LawProvision

logger = logging.getLogger(__name__)

IMPORT_NAME = "text_chunks"
# 행을 만드는 방식(iter_provisions)을 바꾸면 올린다. 파일이 그대로여도 지문이 달라져 다시 넣는다
FORMAT_VERSION = "3"  # 2: 삭제된 조문 빼기, 3: "5의2." 같은 호 번호의 의N 살리기
ADVISORY_LOCK_KEY = 735_100_001  # 백엔드 여러 개가 동시에 켜져도 한 곳만 넣는다
BATCH = 1000

KIND_ORDER = {"LAW": 0, "DECREE": 1, "RULE": 2, "NOTICE": 3}
SUBITEM_LETTERS = "가나다라마바사아자차카타파하"
# 법률·시행령·시행규칙의 guide 청크는 머리말(시행일·소관 부처)이라 뺀다. 고시는 본문이 guide 청크다.
SKIP_TYPES = {"case"}
_ARTICLE_TITLE = re.compile(r"^제\d+조(?:의\d+)?\(([^)]{1,200})\)")
_LEAD_NO = re.compile(r"^\s*(?:제\d+조(?:의\d+)?|[①-⑳]|\d+[.)]|[가-하][.)])?\s*")  # 조·항·호·목 번호

_DELETED = re.compile(r"^<?삭제(?:$|[\s<>&\[\d])")  # "삭제 <날짜>"·"삭제<날짜>"·"<삭제>". "삭제한 …"은 아니다


def is_deleted(text: str) -> bool:
    """번호 뒤가 "삭제 <2019.7.9>"·"<삭제>"뿐인 조문. 현행 내용이 없어 검색·원문에 넣지 않는다."""
    first = _LEAD_NO.sub("", text, count=1).split("\n")[0].strip()
    return bool(_DELETED.match(first)) and len(first) <= 40


_WRAPPED_LINE = re.compile(r"[ \t]{2,}\n[ \t]*")  # 별표 PDF의 줄바꿈 자국: "표시ㆍ광고의 표         \n  시"


@dataclass(frozen=True)
class LawFiles:
    chunks: Path
    registry: Path
    status: Path

    @classmethod
    def default(cls) -> "LawFiles":
        base = settings.law_data_dir
        return cls(base / "data_chunking" / "text_chunks.jsonl", base / "document_registry.csv", base / "document_status.csv")

    def missing(self) -> list[Path]:
        return [p for p in (self.chunks, self.registry, self.status) if not p.is_file()]

    def fingerprint(self) -> str:
        h = hashlib.sha256(f"format-v{FORMAT_VERSION}".encode())
        for path in (self.chunks, self.registry, self.status):
            with path.open("rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
        return h.hexdigest()


def doc_kind(title: str) -> str:
    if "시행령" in title:
        return "DECREE"
    if "시행규칙" in title:
        return "RULE"
    if title.endswith("법률") or title.endswith("법"):
        return "LAW"
    return "NOTICE"


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _current_documents(files: LawFiles) -> dict[str, str]:
    """현행 문서 ID → 법령 이름."""
    titles = {r["document_id"]: (r.get("title") or "").strip() for r in _read_csv(files.registry)}
    current = {r["document_id"] for r in _read_csv(files.status) if r.get("status") == "current"}
    return {d: titles[d] for d in current if titles.get(d)}


_ITEM_SUB = re.compile(r"^\s*(\d+)의(\d+)\.")


def _ref(c: dict) -> str:
    if c.get("article") is not None:
        ref = f"제{c['article']}조" + (f"의{c['article_sub']}" if c.get("article_sub") else "")
        if c.get("paragraph") is not None:
            ref += f"제{c['paragraph']}항"
        if c.get("item") is not None:
            # 데이터에 호의 가지번호 칸이 없어 본문 앞 "5의2."에서 읽는다
            m = _ITEM_SUB.match(c.get("text") or "") if c.get("subitem") is None else None
            ref += f"제{c['item']}호" + (f"의{m.group(2)}" if m and int(m.group(1)) == c["item"] else "")
        sub = c.get("subitem")
        if isinstance(sub, int) and 1 <= sub <= len(SUBITEM_LETTERS):
            ref += f" {SUBITEM_LETTERS[sub - 1]}목"
        return ref
    if c.get("annex_no") is not None:
        ref = f"별표 {c['annex_no']}"
        if c.get("annex_item"):
            ref += f" 제{c['annex_item']}호"
        if c.get("annex_subitem"):
            ref += f" {c['annex_subitem']}목"
        return ref
    return ""


def _depth(c: dict) -> int:
    if c.get("article") is not None:
        return min(2, sum(c.get(k) is not None for k in ("paragraph", "item", "subitem")))
    if c.get("annex_no") is not None:
        return 2 if c.get("annex_subitem") else 1 if c.get("annex_item") else 0
    return 0


def _first_line(value: str) -> str:
    return next((line.strip() for line in value.splitlines() if line.strip()), "")


def iter_provisions(files: LawFiles) -> Iterator[dict]:
    """text_chunks.jsonl에서 현행 법령 조문만 law_provisions 행 모양으로 꺼낸다 (파일 순서 = 문서 안 순서)."""
    docs = _current_documents(files)
    headings: dict[str, str] = {}  # 조·별표 ID → 제목. 하위 항·호·목·별표 행이 물려받는다
    seq: dict[str, int] = {}
    with files.chunks.open(encoding="utf-8") as fh:
        for line in fh:
            c = json.loads(line)
            doc = c.get("document_id")
            title = docs.get(doc)
            ctype = c.get("chunk_type")
            if title is None or ctype in SKIP_TYPES:
                continue
            kind = doc_kind(title)
            raw = (c.get("text") or "").strip()
            cid = c["chunk_id"]
            parent = c.get("parent_id")
            if ctype in ("appendix", "table") and c.get("table_role") == "parent":
                headings[cid] = _first_line(raw)[:300]  # 별표 제목만 기억하고, 내용은 행 청크로 넣는다
                continue
            if ctype == "guide" and kind != "NOTICE":
                continue
            if not raw or is_deleted(raw):
                continue
            body = _WRAPPED_LINE.sub("", raw) if ctype in ("appendix", "table") else raw
            # 조 단위 묶음: 항·호·목은 같은 조(제8조의2는 따로)를, 별표 행은 부모 별표를 따른다
            if c.get("article") is not None:
                group = f"{doc}:A{c['article']}" + (f"-{c['article_sub']}" if c.get("article_sub") else "")
            else:
                group = parent or cid
            if ctype == "article" and (m := _ARTICLE_TITLE.match(body)):
                headings[group] = m.group(1)
            seq[doc] = seq.get(doc, 0) + 1
            ref = _ref(c)
            yield {
                "id": cid[:120],
                "document_id": doc,
                "doc_title": title[:300],
                "doc_kind": kind,
                "ref": ref[:120],
                "heading": (headings.get(group) or headings.get(parent or "") or "")[:300],
                "text": body,
                "depth": _depth(c),
                "seq": seq[doc],
                "group_id": group[:120],
                "search_text": f"{title} {ref} {body}".lower(),  # 미리 소문자로: 한글에 ILIKE는 LIKE보다 몇 배 느리다
            }


def sync_laws(files: LawFiles | None = None, *, force: bool = False) -> str:
    """지문이 바뀌었으면 법령 사본을 다시 넣는다. 결과: LOADED / UNCHANGED / MISSING / BUSY."""
    files = files or LawFiles.default()
    if missing := files.missing():
        logger.info("법령 원문 파일이 없어 자료실 법령 사본을 그대로 둡니다: %s", ", ".join(map(str, missing)))
        return "MISSING"
    fingerprint = files.fingerprint()
    with SessionLocal() as db:
        if not db.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": ADVISORY_LOCK_KEY}).scalar():
            return "BUSY"
        done = db.get(LawImport, IMPORT_NAME)
        if done is not None and done.sha256 == fingerprint and not force:
            return "UNCHANGED"
        db.execute(delete(LawProvision))
        count, batch = 0, []
        for row in iter_provisions(files):
            batch.append(row)
            if len(batch) >= BATCH:
                db.execute(insert(LawProvision), batch)
                count, batch = count + len(batch), []
        if batch:
            db.execute(insert(LawProvision), batch)
            count += len(batch)
        if done is None:
            db.add(LawImport(name=IMPORT_NAME, sha256=fingerprint, row_count=count, loaded_at=utcnow()))
        else:
            done.sha256, done.row_count, done.loaded_at = fingerprint, count, utcnow()
        db.commit()
    logger.info("자료실 법령 사본을 새로 넣었습니다: %d건 (지문 %s)", count, fingerprint[:12])
    return "LOADED"


def sync_laws_quietly() -> None:
    """서버 시작용. 실패해도 서버는 그대로 뜬다 (검색은 예전 사본으로)."""
    try:
        sync_laws()
    except Exception:
        logger.exception("자료실 법령 사본을 넣지 못했습니다. 검색은 예전 사본으로 동작합니다.")


# ---------- 검색 ----------


def _escape_like(word: str) -> str:
    return word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# 법령 줄임말 → 정식 이름. 검색어에 줄임말이 통째로 있으면 법령 이름으로 거른다 (시행령·시행규칙도 함께 나온다).
# 법무가 쓰는 줄임말이 새로 정해지면 여기에 한 줄 더한다. 키에는 띄어쓰기·가운뎃점을 넣지 않는다
LAW_ALIASES = {
    "식품표시광고법": "식품 등의 표시ㆍ광고에 관한 법률",
    "식품표시법": "식품 등의 표시ㆍ광고에 관한 법률",
    "건강기능식품법": "건강기능식품에 관한 법률",
    "건기식법": "건강기능식품에 관한 법률",
    "표시광고법": "표시ㆍ광고의 공정화에 관한 법률",
    "방문판매법": "방문판매 등에 관한 법률",
    "방판법": "방문판매 등에 관한 법률",
    "축산물위생법": "축산물 위생관리법",
    "수입식품법": "수입식품안전관리 특별법",
    "어린이식생활법": "어린이 식생활안전관리 특별법",
    "친환경농어업법": "친환경농어업 육성 및 유기식품 등의 관리ㆍ지원에 관한 법률",
}
_DOTS = re.compile(r"[·ㆍ‧・]")
# "제8조 제1항 제3호"처럼 띄어 쓴 조문 번호를 사본의 모양("제8조제1항제3호")으로 붙인다
_REF_GAP = re.compile(r"(제\d+(?:조|항|호)(?:의\d+)?)\s+(?=제\d+(?:항|호))")
_REF = re.compile(r"(?:제\d+(?:조|항|호)(?:의\d+)?)+")
_MOK = re.compile(r"[가-하]목")


@dataclass
class LawQuery:
    words: list[str]  # 모두 들어 있어야 하는 낱말 (소문자)
    titles: list[str]  # 줄임말로 고른 법령 이름
    ref: str | None  # 맨 앞에 올릴 조문 번호 (사본의 ref 모양)


def parse_law_query(q: str) -> LawQuery:
    tokens = _REF_GAP.sub(r"\1", q).split()
    words: list[str] = []
    titles: list[str] = []
    ref = None
    for i, token in enumerate(tokens):
        if (title := LAW_ALIASES.get(_DOTS.sub("", token))) is not None:
            titles.append(title)
            continue
        if ref is None and _REF.fullmatch(token):
            ref = f"{token} {tokens[i + 1]}" if i + 1 < len(tokens) and _MOK.fullmatch(tokens[i + 1]) else token
        words += [w.lower() for w in _DOTS.split(token) if w]  # "표시ㆍ광고"와 "표시·광고"를 같게
    return LawQuery(words[:8], titles, ref)


def list_articles(db: DbSession, kind: str | None, limit: int, offset: int = 0) -> tuple[list[tuple[LawProvision, int]], int]:
    """검색어가 없을 때의 처음 화면: 조·별표(group_id)마다 맨 앞 줄 하나와 그 아래 항·호·목 개수.

    순서는 법률·시행령·시행규칙·고시 → 법령 이름 → 문서 안 순서. 건수(조·별표 수)와 목록을 한 번에 센다.
    """
    ranked = select(
        LawProvision.id,
        func.row_number().over(partition_by=LawProvision.group_id, order_by=LawProvision.seq).label("n"),
        (func.count().over(partition_by=LawProvision.group_id) - 1).label("children"),
    )
    if kind:
        ranked = ranked.where(LawProvision.doc_kind == kind)
    ranked = ranked.subquery()
    kind_rank = case({k: v for k, v in KIND_ORDER.items()}, value=LawProvision.doc_kind, else_=9)
    rows = db.execute(
        select(LawProvision, ranked.c.children, func.count().over().label("total"))
        .join(ranked, ranked.c.id == LawProvision.id)
        .where(ranked.c.n == 1)
        .order_by(kind_rank, LawProvision.doc_title, LawProvision.seq)
        .offset(offset)
        .limit(limit)
    ).all()
    if not rows and offset:  # 끝을 넘겨 부르면 건수만 다시 센다
        return [], db.scalar(select(func.count()).select_from(ranked).where(ranked.c.n == 1)) or 0
    return [(r[0], r[1]) for r in rows], (rows[0].total if rows else 0)


def search_provisions(db: DbSession, q: str, kind: str | None, limit: int, offset: int = 0) -> tuple[list[LawProvision], int]:
    """띄어쓰기로 나눈 낱말이 모두 들어간 조문 (법령 이름·조문 번호·본문 어디든). 대소문자는 가리지 않는다.
    법령 줄임말(LAW_ALIASES)은 법령 이름으로 거르고, 띄어 쓴 조문 번호는 붙여서 찾는다 (parse_law_query).

    앞에 오는 순서: 번호가 꼭 맞는 조문 → 조문 번호·제목에 낱말이 있는 것 → 법령 이름에 있는 것 → 법률·시행령·시행규칙·고시 → 법령 이름 → 문서 안 순서.
    검색어가 비면 (종류 필터만 건) 전체를 법률·시행령·시행규칙·고시 → 법령 이름 → 문서 안 순서로 준다.
    건수와 목록을 한 번에 센다 (표를 두 번 훑지 않게).
    """
    parsed = parse_law_query(q)
    words = [_escape_like(w) for w in parsed.words]
    conds = [LawProvision.search_text.like(f"%{w}%", escape="\\") for w in words]
    if parsed.titles:
        conds.append(or_(*[LawProvision.doc_title.like(f"%{_escape_like(t)}%", escape="\\") for t in parsed.titles]))
    if kind:
        conds.append(LawProvision.doc_kind == kind)
    kind_rank = case({k: v for k, v in KIND_ORDER.items()}, value=LawProvision.doc_kind, else_=9)
    order = [kind_rank, LawProvision.doc_title, LawProvision.seq]
    if words:
        head = func.lower(LawProvision.ref + " " + LawProvision.heading)
        head_hit = or_(*[head.like(f"%{w}%", escape="\\") for w in words])
        title_hit = or_(*[func.lower(LawProvision.doc_title).like(f"%{w}%", escape="\\") for w in words])
        order = [head_hit.desc(), title_hit.desc(), *order]
    if parsed.ref:  # 번호가 꼭 맞는 조문을 맨 앞에 (제8조를 찾을 때 제18조보다 먼저)
        order = [(LawProvision.ref == parsed.ref).desc(), *order]
    rows = db.execute(
        select(LawProvision, func.count().over().label("total")).where(*conds).order_by(*order).offset(offset).limit(limit)
    ).all()
    if not rows and offset:  # 끝을 넘겨 부르면 건수만 다시 센다
        return [], db.scalar(select(func.count()).select_from(LawProvision).where(*conds)) or 0
    return [r[0] for r in rows], (rows[0].total if rows else 0)
