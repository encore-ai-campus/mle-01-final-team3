"""상위 항목명(합의서 4절)과 쪽 경계 이어지는 청크(합의서 3절)."""
from scripts import add_heading_paths_20261222 as H
from scripts import mark_continued_chunks_20261222 as M
from src.retrieval import continued_chunks as C
from src.retrieval.bm25_retriever import context_header
from src.retrieval.evidence_contract import Evidence

DOC = "doc1"


def chunk(cid, text, page=1, **extra):
    return {"document_id": DOC, "chunk_id": cid, "parent_id": None, "chunk_type": "guide", "text": text,
            "source_path": "guide.json", "source_page": page, "source_span": f"page {page}, lines 1-3", **extra}


def evidence(cid, text="본문"):
    return Evidence(evidenceType="REFERENCE_CASE", documentId=DOC, chunkId=cid, documentTitle="사례집",
                    documentVersion=None, citation=None, quote=text, quoteStartOffset=0, quoteEndOffset=len(text),
                    source={"path": "guide.json", "url": None, "page": 1, "span": "page 1, lines 1-3"},
                    effectiveFrom=None, effectiveTo=None, temporalStatus="UNKNOWN", applicability="UNVERIFIED",
                    conditions=[], score={"retrieval": 0.5, "rerank": None})


# ---------------------------------------------------------------- 상위 항목명
def test_ingredient_name_from_title_then_text():
    assert H.ingredient_name("1048710_2-1 인삼", []) == ("인삼", "title")
    assert H.ingredient_name("건강기능식품 기능성 원료 소비자 리포트_유크림농축분말(제2023-42호)", []) == (
        "유크림농축분말", "title")
    text = [chunk("a", "건강기능식품 기능성 원료 소비자 리포트\n원료명 허니부쉬추출발효분말\n개요")]
    assert H.ingredient_name("건강기능식품 기능성 원료 소비자 리포트(제2021-12호)", text) == (
        "허니부쉬추출발효분말", "text")
    second_line = [chunk("a", "건강기능식품 기능성 원료 소비자 리포트\n저분자콜라겐펩타이드 제 호 주식회사 - ( 2024-34 ), -")]
    assert H.ingredient_name("건강기능식품 기능성 원료 소비자 리포트(제2024-34호)", second_line) == (
        "저분자콜라겐펩타이드", "text")


def test_item_heading_needs_a_following_subheading():
    assert H.item_heading(["2-25 가르시니아캄보지아 추출물", "1) 제조기준"], 0) == (
        "2-25", "2-25 가르시니아캄보지아 추출물")
    assert H.item_heading(["3-1 비타민 A", "3-1-1 비타민 A(제1법)"], 0) == ("3-1", "3-1 비타민 A")
    assert H.item_heading(["1-6 비타민 B", "1", "1) 제조기준"], 0) == ("1-6", "1-6 비타민 B1")
    assert H.item_heading(["1-17 철 1-17 철", "1) 제조기준"], 0) == ("1-17", "1-17 철")       # 신구 대비표
    assert H.item_heading(["2-1 붕해시험법 ······ 12", "2-2 내용량"], 0) is None               # 목차
    assert H.item_heading(["2-25 가르시니아캄보지아 추출물", "본문 문장"], 0) is None


def test_notice_paths_carry_item_and_subheading_to_later_chunks():
    chunks = [chunk("a", "2-25 가르시니아캄보지아 추출물\n1) 제조기준\n(1) 원재료"),
              chunk("b", "3) 최종제품의 요건\n(1) 성상"),
              chunk("c", "(3) 섭취 시 주의사항"),
              chunk("d", "고시 제2026-43호(2026. 6. 11.), 시행일(2027.1.1.)\n2-26 다른 원료\n1) 제조기준")]
    paths = H.notice_paths(chunks)
    assert paths[0] == ["2-25 가르시니아캄보지아 추출물"]
    assert paths[1] == ["2-25 가르시니아캄보지아 추출물", "3) 최종제품의 요건"]   # 세부 제목 줄로 시작
    assert paths[2] == ["2-25 가르시니아캄보지아 추출물", "3) 최종제품의 요건"]
    assert paths[3] == ["2-26 다른 원료"]                          # 표시 줄은 건너뛰고 청크가 여는 품목


def test_context_header_adds_heading_path_only_when_present():
    titles = {DOC: "건강기능식품의 기준 및 규격"}
    plain = chunk("a", "본문")
    assert context_header(plain, titles, {}) == "건강기능식품의 기준 및 규격"
    with_path = chunk("a", "본문", heading_path=["2-25 가르시니아캄보지아 추출물", "3) 최종제품의 요건"])
    assert context_header(with_path, titles, {}) == (
        "건강기능식품의 기준 및 규격 | 2-25 가르시니아캄보지아 추출물 | 3) 최종제품의 요건")
    in_title = chunk("a", "본문", heading_path=["인삼"])
    assert context_header(in_title, {DOC: "1048710_2-1 인삼"}, {}) == "1048710_2-1 인삼"


# ---------------------------------------------------------------- 이어지는 청크
def test_continues_rule():
    assert M.continues("표시하여야 하며, 제품의 원재료명은 제조에 사용한 순서대로 표", "시하여야 한다.")
    assert not M.continues("제품의 원재료명은 제조에 사용한 순서대로 표시하여야 한다.", "다음 문장이다.")
    assert not M.continues("표시하여야 하며, 제품의 원재료명은 제조에 사용한 순서대로 표", "1) 새 항목")
    assert not M.continues("짧은 줄", "시하여야 한다.")
    assert not M.continues("125 과·채주스 갓짜낸신선한사과 웰팜 영농조합법인", "126 과·채주스 다른 제품 이름")


def test_pairs_skip_running_header_and_footer():
    rows = []
    for page, word in zip(range(1, 5), "가나다라"):
        rows.append(chunk(f"{DOC}:PG{page:03d}:S1", f"식품등의 표시기준\n1) {page}쪽 새 항목이다.", page))
        rows.append(chunk(f"{DOC}:PG{page:03d}:S2", f"{word}항목을 표시하여야 하며, 원재료명은 제조에 사용한 순서대로 표\n"
                          f"법제처 {page} 국가법령정보센터", page))
    rows[2]["text"] = "식품등의 표시기준\n시하여야 한다."
    found = M.pairs(rows)
    assert [(a["chunk_id"], b["chunk_id"]) for a, b in found] == [(f"{DOC}:PG001:S2", f"{DOC}:PG002:S1")]


def test_continuation_option_is_off_by_default():
    assert C.enabled({}) is False
    assert C.enabled({"SEARCH_ATTACH_CONTINUATION": "1"}) is True


def test_attach_adds_neighbours_once_and_links_back():
    chunks = {"a": chunk("a", "앞 쪽 끝", 1, continues_to="b"),
              "b": chunk("b", "다음 쪽 처음", 2, continued_from="a", continues_to="c"),
              "c": chunk("c", "그다음 쪽", 3, continued_from="b")}
    out = C.attach([evidence("b"), evidence("a")], chunks)
    assert [e.chunkId for e in out] == ["b", "c", "a"]          # a 는 이미 근거라 다시 넣지 않는다
    assert out[1].supportingSources[0].chunkId == "b" and out[1].source.page == 3
    assert out[1].quote == "그다음 쪽" and out[1].citation is None
    alone = C.attach([evidence("b")], chunks)
    assert [e.chunkId for e in alone] == ["b", "a", "c"]          # 앞 쪽, 다음 쪽 순
    assert "앞 쪽" in alone[1].conditions[-1] and "다음 쪽" in alone[2].conditions[-1]
    assert C.attach([evidence("x")], chunks)[0].chunkId == "x"
