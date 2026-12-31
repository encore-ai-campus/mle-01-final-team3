"""과징금 고시 그림 5개와 현행 부칙을 후보 청크에 넣는다 (2026-12-22 팀 합의서 3·4절).

- 그림: 본문에는 <img id="..."> 표시만 있다. law.go.kr 개정고시 전문 PDF(flSeq=164844381,
  공정거래위원회고시 제2026-7호)에서 옮긴 표를 `<본문 청크 ID>:F00N` 청크로 만든다.
  chunk_type=table, table_role=figure. 검색 색인에서는 빠지고(corpus.load_index_chunks),
  본문 청크가 검색되면 함께 붙는다(SEARCH_ATTACH_FIGURES=1).
- 부칙: 원문 JSON 부칙내용 9개 중 현행 제2026-7호만 `DOC_…:ADD001` 청크로 넣는다.
  과거 판 8개는 알려진 누락으로 진행 기록에 남긴다.

입력·출력: tmp/chunking_candidate_20261222/text_chunks_dated.jsonl (같은 파일을 고친다).
이미 넣은 F·ADD 청크는 지우고 다시 넣으므로 여러 번 실행해도 결과가 같다.
그림 표 내용: tmp/chunking_candidate_20261222/penalty_notice_figures.json
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "tmp" / "chunking_candidate_20261222"
CHUNKS = CANDIDATE / "text_chunks_dated.jsonl"
FIGURES = CANDIDATE / "penalty_notice_figures.json"
DOC = "DOC_표시·광고의 공정화에 관한 법"
SOURCE_JSON = ("data/data_parsing/law/표시·광고의 공정화에 관한 법률 위반사업자등에 대한 "
               "과징금부과 세부기준 등에 관한 고시.json")
PDF = "law.go.kr flDownload.do?flSeq=164844381"
CURRENT_ADDENDUM_INDEX = 8          # AdmRulService.부칙.부칙내용[8] = 제2026-7호
ADDENDUM_ID = f"{DOC}:ADD001"
FIGURE_ID = re.compile(r":F\d{3}$")
IMG = re.compile(r'<img id="(\d+)"></img>')


def base(parent: dict) -> dict:
    keep = ("document_id", "source_path", "source_id", "source_page", "article", "paragraph", "item",
            "subitem", "article_sub")
    return {k: parent.get(k) for k in keep}


def main() -> None:
    chunks = [json.loads(line) for line in CHUNKS.open(encoding="utf-8")]
    chunks = [c for c in chunks if not (c["document_id"] == DOC and
                                        (FIGURE_ID.search(c["chunk_id"]) or c["chunk_id"] == ADDENDUM_ID))]
    by_id = {c["chunk_id"]: c for c in chunks}
    figures = json.loads(FIGURES.read_text(encoding="utf-8"))["figures"]

    attach: dict[str, list[dict]] = {}
    for fig in figures:
        parent = by_id[fig["chunk_id"]]
        marker = f'<img id="{fig["img_id"]}"></img>'
        offset = parent["text"].find(marker)
        assert offset >= 0 and parent["text"].count(marker) == 1, fig["img_id"]
        before = parent["text"][:offset]
        assert re.sub(r"\s", "", fig["after"]).replace("ㆍ", "") in re.sub(r"\s", "", before).replace("ㆍ", ""), \
            f"그림 {fig['img_id']} 바로 앞 문장이 본문과 다름"
        attach.setdefault(fig["chunk_id"], []).append({**fig, "offset": offset})

    out, made = [], 0
    for chunk in chunks:
        out.append(chunk)
        for n, fig in enumerate(sorted(attach.get(chunk["chunk_id"], []), key=lambda f: f["offset"]), 1):
            cid = f"{chunk['chunk_id']}:F{n:03d}"
            out.append({**base(chunk), "chunk_id": cid, "parent_id": chunk["chunk_id"],
                        "chunk_type": "table", "table_role": "figure", "text": fig["text"],
                        "source_chunk_id": cid,
                        "source_span": f"그림 {fig['img_id']} / 원문 PDF {fig['pdf_page']}쪽 ({PDF})",
                        "figure_id": fig["img_id"], "figure_offset_in_parent": fig["offset"],
                        **({"figure_note": fig["note"]} if fig.get("note") else {})})
            made += 1
        if chunk["chunk_id"] == f"{DOC}:SEC012":
            source = json.loads((ROOT / SOURCE_JSON).read_text(encoding="utf-8"))
            text = source["AdmRulService"]["부칙"]["부칙내용"][CURRENT_ADDENDUM_INDEX]
            assert text.startswith("부칙 <제2026-7호"), text[:30]
            out.append({**base(chunk), "chunk_id": ADDENDUM_ID, "parent_id": None, "chunk_type": "addendum",
                        "text": text, "source_chunk_id": ADDENDUM_ID,
                        "source_span": f"부칙 <제2026-7호, 2026. 6. 11.> / 부칙내용[{CURRENT_ADDENDUM_INDEX}]",
                        "provision_label": "부칙 <제2026-7호>"})
    assert made == len(figures) == 5, made
    assert sum(c["chunk_id"] == ADDENDUM_ID for c in out) == 1
    ids = [c["chunk_id"] for c in out]
    assert len(ids) == len(set(ids))
    CHUNKS.write_text("".join(json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n" for c in out),
                      encoding="utf-8", newline="\n")
    print(json.dumps({"chunks": len(out), "figures": made, "addendum": ADDENDUM_ID}, ensure_ascii=False))


if __name__ == "__main__":
    main()
