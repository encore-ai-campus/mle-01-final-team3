"""BM25 검색기: 문맥 머리말, 검색 순위·출처, 검색 범위, Hit 판정."""
import pytest

from src.retrieval.bm25_retriever import BM25Retriever, annex_row_headings, context_header, index_text
from scripts.run_retrieval_poc import judge

TITLES = {"law": "식품 등의 표시ㆍ광고에 관한 법률"}


def _c(cid, ctype, text, **extra):
    return {"document_id": cid.split(":")[0], "chunk_id": cid, "chunk_type": ctype, "text": text,
            "source_path": "data/data_parsing/law/x.json", "source_page": None, **extra}


CHUNKS = [
    _c("law:A008", "article", "제8조(부당한 표시 또는 광고행위의 금지)", article=8, source_span="제8조"),
    _c("law:A008:P001:I003", "item", "3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고",
       article=8, paragraph=1, item=3, source_span="제8조 제1항 제3호"),
    _c("law:A008:P001:I005", "item", "5. 소비자를 기만하는 표시 또는 광고",
       article=8, paragraph=1, item=5, source_span="제8조 제1항 제5호"),
    _c("guide:PG001", "guide", "과자류의 영양성분 표시 방법 안내", source_span="page 1"),
    _c("case:R1", "case", "과징금 처분: 원산지 표시 위반", source_span="record 1"),
]


def test_context_header_adds_title_article_heading_and_span():
    headings = {"law:A008": "제8조(부당한 표시 또는 광고행위의 금지)"}
    h = context_header(CHUNKS[1], TITLES, headings)
    assert h == "식품 등의 표시ㆍ광고에 관한 법률 | 제8조(부당한 표시 또는 광고행위의 금지) | 제8조 제1항 제3호"
    # 비법령 청크는 제목(없으면 파일명)만
    assert context_header(CHUNKS[3], TITLES, headings) == "x"


def test_appendix_item_heading_is_index_context_only():
    rows = [
        _c("law:B001:R023", "appendix", "5. 소비자를 기만하는 다음 각 목의 표시 또는 광고",
           table_role="row", parent_id="law:B001", source_span="별표 1 / 원본 줄 66-66"),
        _c("law:B001:R034", "appendix", "카. 사용이 금지된 식품첨가물이 함유되지 않았다는 내용",
           table_role="row", parent_id="law:B001", source_span="별표 1 / 원본 줄 94-96"),
        _c("law:B001:R036", "appendix", "7. 객관적인 근거 없이 다른 제품과 부당하게 비교하는 다음 각 목",
           table_role="row", parent_id="law:B001", source_span="별표 1 / 원본 줄 100-101"),
        _c("law:B001:R037", "appendix", "가. 비교대상 및 비교기준이 명확하지 않은 표시ㆍ광고",
           table_role="row", parent_id="law:B001", source_span="별표 1 / 원본 줄 102-103"),
        _c("other:B001:R038", "appendix", "나. 다른 문서의 목 행",
           table_role="row", parent_id="other:B001", source_span="별표 1 / 원본 줄 104"),
    ]
    headings = annex_row_headings(list(reversed(rows)))
    r34 = index_text(rows[1], TITLES, {}, headings)
    r37 = index_text(rows[3], TITLES, {}, headings)
    assert "5. 소비자를 기만하는 다음 각 목" in r34
    assert "7. 객관적인 근거 없이 다른 제품과 부당하게 비교" in r37
    assert "5. 소비자를 기만" not in r37
    assert rows[1]["text"] == "카. 사용이 금지된 식품첨가물이 함유되지 않았다는 내용"
    assert "다른 문서의 목 행" not in r37


def test_search_ranks_target_item_first_with_source():
    r = BM25Retriever.from_chunks(CHUNKS, titles=TITLES)
    hits = r.search("일반식품을 건강기능식품으로 인식하게 하는 광고는 어떤 조항 위반인가요?", k=3)
    assert hits[0].chunk_id == "law:A008:P001:I003"
    assert hits[0].source_span == "제8조 제1항 제3호"
    assert hits[0].source_path == "data/data_parsing/law/x.json"
    assert hits[0].document_title == TITLES["law"]
    assert [h.rank for h in hits] == [1, 2, 3]


def test_judge_strict_and_lenient():
    r = BM25Retriever.from_chunks(CHUNKS, titles=TITLES)
    hits = r.search("소비자 기만 광고", k=3)
    case = {"answer": {"relevant_chunk_ids": ["law:A008:P001:I003"],
                       "allowed_answer_chunk_ids": [],
                       "citation": "5. 소비자를 기만하는 표시 또는 광고"}}
    v = judge(hits, case)
    # 엄격 기준 정답(I003)은 소비자 기만 질의 top-3 밖일 수 있으나, 인용문 일치로 lenient 는 1위
    assert v["lenient_first_rank"] == 1
    assert v["lenient"]["Hit@1"] == 1
    assert "citation_in_text" in v["match_reasons"]["law:A008:P001:I005"]
    assert v["strict"]["Hit@1"] == 0


def test_scope_filters_law_and_reference():
    chunks = [
        _c("law:A008:P001:I003", "item", "3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고",
           article=8, paragraph=1, item=3, source_span="제8조 제1항 제3호"),
        {**_c("book:PG034", "guide", "일반식품 광고 사례: 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고"
              " 일반식품 일반식품"), "source_path": "data/data_parsing/해설서, 사례/사례집.json"},
        {**_c("notice:PG001", "guide", "건강기능식품 인식 광고 고시"),
         "source_path": "data/data_parsing/02_일반식품/법령_고시/현재/광고규정/규정.json"},
        # 질의와 무관한 청크: 코퍼스가 너무 작으면 BM25Okapi IDF 가 음수가 돼 점수가 0 이하로 떨어진다
        *[_c(f"filler:{i}", "guide", f"축산물 위생 점검 절차 {i}") for i in range(6)],
    ]
    r = BM25Retriever.from_chunks(chunks, titles=TITLES)
    q = "일반식품을 건강기능식품으로 인식하게 하는 광고"
    assert r.search(q, k=1, scope="all")[0].chunk_id == "book:PG034"
    law = r.search(q, k=5, scope="law")
    assert {h.chunk_id for h in law} == {"law:A008:P001:I003", "notice:PG001"}   # 법령_고시 폴더도 법령
    assert [h.rank for h in law] == [1, 2]                                        # 범위 안에서 순위를 다시 매김
    assert [h.chunk_id for h in r.search(q, k=5, scope="reference")] == ["book:PG034"]
    ranks = r.rank_of(q, ["law:A008:P001:I003", "book:PG034"], scope="law")
    assert ranks["book:PG034"] is None                                            # 범위 밖
    assert ranks["law:A008:P001:I003"]["rank"] in (1, 2)
    with pytest.raises(ValueError):
        r.search(q, scope="cases")


def test_current_only_drops_past_and_scheduled():
    chunks = [
        _c("law:A008:P001:I003", "item", "3. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고",
           article=8, paragraph=1, item=3, source_span="제8조 제1항 제3호"),
        _c("old:PG001", "guide", "2. 건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려가 있는 표시 또는 광고 일반식품"),
        _c("future:PG001", "guide", "건강기능식품으로 인식할 우려가 있는 광고 일반식품 일반식품"),
        _c("book:PG001", "guide", "일반식품 건강기능식품 인식 광고 사례"),
        *[_c(f"filler:{i}", "guide", f"축산물 위생 점검 절차 {i}") for i in range(6)],
    ]
    statuses = {"law": "current", "old": "past", "future": "scheduled", "book": "not_applicable"}
    r = BM25Retriever.from_chunks(chunks, titles=TITLES, statuses=statuses)
    q = "일반식품을 건강기능식품으로 인식하게 하는 광고"
    every = {h.chunk_id for h in r.search(q, k=10)}
    assert {"old:PG001", "future:PG001"} <= every
    cur = r.search(q, k=10, current_only=True)
    assert {h.chunk_id for h in cur} == {"law:A008:P001:I003", "book:PG001"}   # 참고자료는 남긴다
    assert {h.doc_status for h in cur} == {"current", "not_applicable"}
    assert r.scope_size("all", current_only=True) == len(chunks) - 2
    assert r.rank_of(q, ["old:PG001"], current_only=True) == {"old:PG001": None}


def test_current_only_requires_status_table():
    r = BM25Retriever.from_chunks(CHUNKS, titles=TITLES)
    with pytest.raises(ValueError, match="document_status"):
        r.search("건강기능식품", current_only=True)


def test_summarize_averages_hits():
    from scripts.run_retrieval_poc import summarize

    runs = [{"verdict": {"strict": {f"Hit@{k}": h for k in (1, 3, 5, 10)},
                         "lenient": {f"Hit@{k}": 1 for k in (1, 3, 5, 10)}}} for h in (1, 0, 0, 1)]
    s = summarize(runs)
    assert s["n"] == 4 and s["strict"]["Hit@1"] == 0.5 and s["lenient"]["Hit@10"] == 1.0


def test_no_overlap_returns_nothing():
    r = BM25Retriever.from_chunks(CHUNKS, titles=TITLES)
    assert r.search("?! ...", k=3) == []          # 남는 토큰 없음
    assert r.search("우주선 발사", k=3) == []      # 겹치는 토큰 없음(점수 0)


def test_empty_query_has_no_diagnostic_rank():
    r = BM25Retriever.from_chunks(CHUNKS, titles=TITLES)
    assert r.rank_of("", ["law:A008"]) == {"law:A008": None}
