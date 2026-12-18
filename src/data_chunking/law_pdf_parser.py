"""국가법령정보센터 법령 PDF → 조·항·호·목 구조 JSON → 조문 청크.

Open API 법령 JSON 을 구할 수 없는 법령(처분이 인용하는 식품위생법 등)을 PDF 로 넣기 위한 규칙 파서다.
OCR 이 아닌 텍스트 PDF(pdfplumber)를 전제로 한다.

파싱 규칙
- 쪽 머리말(법령명 한 줄)과 바닥글(`법제처 N 국가법령정보센터`)을 지운다.
- 본문은 내용이 붙은 첫 `제1조(…)` 줄부터 첫 `부칙` 줄 전까지(앞쪽 목차, 뒤쪽 부칙·별표 제외).
- 단위 시작 줄: 조 `제N조(의M)(제목)` / `제N조 삭제`, 항 `①…`, 호 `N.`·`N의M.`, 목 `가.`.
  PDF 줄바꿈 때문에 `2016. 2. 3.` 같은 날짜나 `제1항에 따라` 같은 문장이 줄 첫머리에 올 수 있으므로,
  번호가 앞 단위의 다음 번호일 때만 새 단위로 본다(아니면 앞 단위 본문의 이어진 줄).
- 시행예정 조문: PDF 는 개정 조문을 현행 판 뒤에 시행예정 판으로 한 번 더 싣고 `[시행일: 날짜] 제N조` 를 붙인다.
  날짜가 문서 시행일보다 뒤인 조 전체 표시는 그 판을 본문에서 빼고 document.excluded_future_versions 에 남긴다
  (코퍼스 `현재` 기준 — 같은 조를 현행 판으로만 둔다).
- 줄 잇기: 법령 PDF 는 글자 폭으로 줄을 바꿔 단어 중간에서 끊기는 일이 많으므로 공백 없이 잇는다.
  앞 줄이 문장부호(`.,)>」`)로 끝나면 공백 하나를 둔다.

청크 ID 는 기존 법령 청크와 같은 규칙(법정 번호 기준):
  조 {doc}:A004, 조의2 {doc}:A004:V002, 항 :P001, 호 :I007, 호의2 :I004:V002, 목(가=1) :M001
  항 없이 바로 호가 오면 {doc}:A021:I007.

사용:
  python -m src.data_chunking.law_pdf_parser <pdf> [--out data/data_parsing/law/<법령명>.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PARSER_NAME = "law_pdf_parser"
PARSER_VERSION = "1.0"

CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑㉒㉓㉔㉕㉖㉗㉘㉙㉚㉛㉜㉝㉞㉟"
HANGUL_ORDER = "가나다라마바사아자차카타파하"

FOOTER_RE = re.compile(r"^법제처\s+\d+\s+국가법령정보센터$")
HEADER_META_RE = re.compile(r"\[시행\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\]\s*\[(\S+)\s+제(\d+(?:-\d+)?)호,\s*"
                            r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.,\s*([^\]]+)\]")
ARTICLE_RE = re.compile(r"^제(\d+)조(?:의(\d+))?(?:\(([^)]*)\)\s*(.*)|\s+(삭제.*))$")
PARA_RE = re.compile(rf"^([{CIRCLED}])\s*(.*)$")
ITEM_RE = re.compile(r"^(\d+)(?:의(\d+))?\.\s*(.*)$")
SUB_RE = re.compile(rf"^([{HANGUL_ORDER}])\.\s*(.*)$")
FUTURE_RE = re.compile(r"^\[시행일\s*:\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\]\s*(.*)$")
FUTURE_TARGET_RE = re.compile(r"^제(\d+)조(?:의(\d+))?$")
HEADING_RE = re.compile(r"^제\d+(장|절|관)(\s|$)")
ADDENDA_RE = re.compile(r"^부칙(\s|<|$)")
_JOIN_SPACE_AFTER = tuple(".,)>」]")


def _date(y, m, d) -> str:
    return date(int(y), int(m), int(d)).isoformat()


def _join(text: str, line: str) -> str:
    if not text:
        return line
    return text + (" " if text.endswith(_JOIN_SPACE_AFTER) else "") + line


def read_lines(pdf_path: Path) -> tuple[str, list[tuple[int, str]]]:
    import pdfplumber
    lines: list[tuple[int, str]] = []
    title = None
    with pdfplumber.open(pdf_path) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            raw = [ln.strip() for ln in (page.extract_text() or "").splitlines()]
            raw = [ln for ln in raw if ln]
            if title is None and raw:
                title = raw[0]
            if raw and raw[0] == title:            # 쪽 머리말
                raw = raw[1:]
            lines.extend((page_no, ln) for ln in raw if not FOOTER_RE.match(ln))
    return title or "", lines


def _new_article(m: re.Match, page: int) -> dict:
    no, branch, title, rest, deleted = m.groups()
    head = f"제{no}조" + (f"의{branch}" if branch else "") + (f"({title})" if title is not None else "")
    text = head + (f" {rest}" if rest else "") + (f" {deleted}" if deleted else "")
    return {"article": int(no), "branch": int(branch) if branch else None, "title": title,
            "text": text.strip(), "page": page, "paragraphs": [], "items": []}


def parse(pdf_path: Path) -> dict:
    title, lines = read_lines(pdf_path)
    parsed = parse_lines(title, lines)
    parsed["document"]["source_pdf"] = pdf_path.name
    parsed["document"]["source_pdf_sha256"] = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    return parsed


def parse_lines(title: str, lines: list[tuple[int, str]]) -> dict:
    """(쪽 번호, 줄) 목록 → 구조. 머리말·바닥글은 read_lines 에서 이미 지운 상태."""
    meta_line = next((ln for _, ln in lines[:6] if HEADER_META_RE.search(ln)), "")
    mm = HEADER_META_RE.search(meta_line)
    if not mm:
        raise ValueError(f"[시행 …] [법률 제N호 …] 머리말을 찾지 못함: {title}")
    effective = _date(*mm.group(1, 2, 3))
    kind, number = mm.group(4), mm.group(5)
    promulgated = _date(*mm.group(6, 7, 8))

    start = next((i for i, (_, ln) in enumerate(lines)
                  if (m := ARTICLE_RE.match(ln)) and m.group(1) == "1" and (m.group(4) or m.group(5))), None)
    if start is None:
        raise ValueError("본문 제1조를 찾지 못함")
    end = next((i for i in range(start, len(lines)) if ADDENDA_RE.match(lines[i][1])), len(lines))

    articles: list[dict] = []
    art = para = item = sub = None
    future_markers: list[dict] = []
    annotations = 0

    def target() -> dict | None:
        return sub or item or para or art

    for page, line in lines[start:end]:
        if HEADING_RE.match(line):
            continue  # 장·절·관 제목(구조 노드로 쓰지 않는다)
        if (fm := FUTURE_RE.match(line)):
            future_markers.append({"date": _date(*fm.group(1, 2, 3)), "target": fm.group(4).strip(),
                                   "after_article_index": len(articles) - 1})
            continue
        m = ARTICLE_RE.match(line)
        if m and (m.group(3) is not None or m.group(5)):
            no = int(m.group(1))
            if not articles or no >= articles[-1]["article"]:
                art = _new_article(m, page)
                articles.append(art)
                para = item = sub = None
                # 조 제목 줄에 ①이 바로 이어지면 그 뒤는 제1항
                head, sep, rest = art["text"].partition(" " + CIRCLED[0])
                if sep:
                    art["text"] = head
                    para = {"paragraph": 1, "text": f"{CIRCLED[0]} {rest.strip()}".strip(), "page": page, "items": []}
                    art["paragraphs"].append(para)
                continue
        if art is None:
            continue
        if line.startswith("[") and line.endswith("]"):          # [본조신설 …] [전문개정 …] 등 → 조 주석
            art.setdefault("annotations", []).append(line)
            annotations += 1
            continue
        if (pm := PARA_RE.match(line)):
            no = CIRCLED.index(pm.group(1)) + 1
            if no == len(art["paragraphs"]) + 1:
                para = {"paragraph": no, "text": f"{pm.group(1)} {pm.group(2)}".strip(), "page": page, "items": []}
                art["paragraphs"].append(para)
                item = sub = None
                continue
        if (im := ITEM_RE.match(line)):
            no, branch = int(im.group(1)), int(im.group(2)) if im.group(2) else None
            siblings = (para or art)["items"]
            prev = siblings[-1] if siblings else None
            ok = (no == 1 and branch is None and prev is None) or (
                prev is not None and ((no == prev["item"] + 1 and branch is None) or
                                      (no == prev["item"] and branch is not None and branch > (prev["branch"] or 1))))
            if ok:
                label = f"{no}" + (f"의{branch}" if branch else "") + "."
                item = {"item": no, "branch": branch, "text": f"{label} {im.group(3)}".strip(), "page": page,
                        "subitems": []}
                siblings.append(item)
                sub = None
                continue
        if (sm := SUB_RE.match(line)) and item is not None:
            no = HANGUL_ORDER.index(sm.group(1)) + 1
            if no == len(item["subitems"]) + 1:
                sub = {"subitem": no, "label": sm.group(1), "text": f"{sm.group(1)}. {sm.group(2)}".strip(),
                       "page": page}
                item["subitems"].append(sub)
                continue
        unit = target()
        unit["text"] = _join(unit["text"], line)

    # 시행예정 판 제외: 문서 시행일보다 뒤인 '조 전체' 표시는 바로 앞에 나온 같은 조를 뺀다
    excluded, drop = [], set()
    for fm in future_markers:
        tm = FUTURE_TARGET_RE.match(fm["target"])
        if fm["date"] <= effective or not tm:
            if tm is None and fm["date"] > effective:
                excluded.append({"target": fm["target"], "effective": fm["date"], "action": "kept_partial_marker"})
            continue
        key = (int(tm.group(1)), int(tm.group(2)) if tm.group(2) else None)
        for idx in range(fm["after_article_index"], -1, -1):
            a = articles[idx]
            if (a["article"], a["branch"]) == key:
                drop.add(idx)
                twin = any((b["article"], b["branch"]) == key for j, b in enumerate(articles) if j != idx)
                excluded.append({"target": fm["target"], "effective": fm["date"],
                                 "action": "dropped_future_version" if twin else "dropped_not_yet_in_force"})
                break
    kept = [a for i, a in enumerate(articles) if i not in drop]

    return {
        "document": {
            "title": title, "law_kind": kind, "notice_number": f"{kind} 제{number if '-' in number else int(number)}호",
            "promulgated_date": promulgated, "effective_date": effective,
            "source_pdf": None, "source_pdf_sha256": None,
            "extraction_method": "pdfplumber+rule_law_structure", "parser": PARSER_NAME,
            "parser_version": PARSER_VERSION,
            "article_count": len(kept), "annotation_lines": annotations,
            "excluded_future_versions": excluded,
        },
        "articles": kept,
    }


# ---------------------------------------------------------------- 청크
def _base(doc, cid, kind, text, src, parent, page, span, **loc):
    return {"document_id": doc, "chunk_id": cid, "parent_id": parent, "chunk_type": kind, "text": text.strip(),
            "source_path": src, "source_id": doc, "source_chunk_id": cid, "source_page": page,
            "source_span": span, "article": loc.get("article"), "article_sub": loc.get("article_sub"), "paragraph": loc.get("paragraph"),
            "item": loc.get("item"), "subitem": loc.get("subitem")}


def chunks(parsed: dict, doc_id: str, source_path: str) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()

    def add(cid, *args, **kw):
        if cid in seen or not args[1].strip():   # 같은 ID(중복 판)는 처음 것만
            return None
        seen.add(cid)
        rows.append(_base(doc_id, cid, args[0], args[1], source_path, *args[2:], **kw))
        return cid

    for a in parsed["articles"]:
        an, ab = a["article"], a["branch"]
        alabel = f"제{an}조" + (f"의{ab}" if ab else "")
        aid = f"{doc_id}:A{an:03d}" + (f":S{ab:03d}" if ab else "")
        if add(aid, "article", a["text"], None, a["page"], alabel, article=an, article_sub=ab) is None:
            continue

        def add_items(items, parent, pspan, pn):
            for it in items:
                inn, ib = it["item"], it["branch"]
                iid = f"{parent}:I{inn:03d}" + (f":V{ib:03d}" if ib else "")
                ispan = f"{pspan} 제{inn}" + (f"의{ib}" if ib else "") + "호"
                add(iid, "item", it["text"], parent, it["page"], ispan, article=an, article_sub=ab, paragraph=pn, item=inn)
                for s in it["subitems"]:
                    add(f"{iid}:M{s['subitem']:03d}", "subitem", s["text"], iid, s["page"],
                        f"{ispan} {s['label']}목", article=an, article_sub=ab, paragraph=pn, item=inn, subitem=s["subitem"])

        add_items(a["items"], aid, alabel, None)
        for p in a["paragraphs"]:
            pid = f"{aid}:P{p['paragraph']:03d}"
            pspan = f"{alabel} 제{p['paragraph']}항"
            add(pid, "paragraph", p["text"], aid, p["page"], pspan, article=an, article_sub=ab, paragraph=p["paragraph"])
            add_items(p["items"], pid, pspan, p["paragraph"])
    return rows


def is_parsed_law(data: dict) -> bool:
    return data.get("document", {}).get("parser") == PARSER_NAME


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="기본: data/data_parsing/law/<법령명>.json")
    args = ap.parse_args()
    parsed = parse(args.pdf)
    out = args.out or ROOT / "data" / "data_parsing" / "law" / f"{parsed['document']['title']}.json"
    out.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    d = parsed["document"]
    print(json.dumps({"out": str(out), "title": d["title"], "notice_number": d["notice_number"],
                      "effective_date": d["effective_date"], "articles": d["article_count"],
                      "excluded_future_versions": len(d["excluded_future_versions"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
