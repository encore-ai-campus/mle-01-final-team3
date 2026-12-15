import json
from urllib.parse import unquote

from src.retrieval.source_links import source_url


def _write(root, name, data):
    path = root / "data" / "data_parsing" / "law" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return f"data/data_parsing/law/{name}"


def _law(root):
    return _write(root, "law_a.json", {"법령": {
        "기본정보": {"법령명_한글": "식품 등의 표시ㆍ광고에 관한 법률 시행령"},
        "별표": {"별표단위": [
            {"별표번호": "0001", "별표서식PDF파일링크": "/LSW/flDownload.do?flSeq=11"},
            {"별표번호": "0002", "별표서식PDF파일링크": "/LSW/flDownload.do?flSeq=22"},
        ]},
    }})


def test_annex_parent_and_row_link_to_that_annex_pdf(tmp_path):
    path = _law(tmp_path)
    parent = {"chunk_id": "d:B002", "chunk_type": "appendix", "source_path": path}
    row = {"chunk_id": "d:B002:R003", "chunk_type": "appendix", "source_path": path}
    assert source_url(parent, tmp_path) == "https://www.law.go.kr/LSW/flDownload.do?flSeq=22"
    assert source_url(row, tmp_path) == "https://www.law.go.kr/LSW/flDownload.do?flSeq=22"


def test_statute_article_links_to_article_page(tmp_path):
    path = _law(tmp_path)
    chunk = {"chunk_id": "d:A003:P001", "chunk_type": "paragraph", "source_path": path,
             "article": 3, "article_sub": 2}
    assert unquote(source_url(chunk, tmp_path)) == \
        "https://www.law.go.kr/법령/식품등의표시ㆍ광고에관한법률시행령/제3조의2"


def test_admin_rule_uses_rule_page_and_annex_pdf(tmp_path):
    path = _write(tmp_path, "rule.json", {"AdmRulService": {
        "행정규칙기본정보": {"행정규칙명": "식품등의 부당한 표시 또는 광고의 내용 기준"},
        "별표": {"별표단위": {"별표번호": "0001", "별표서식PDF파일링크": "/LSW/flDownload.do?flSeq=7"}},
    }})
    article = {"chunk_id": "r:A001", "chunk_type": "article", "source_path": path, "article": 1}
    table = {"chunk_id": "r:B001", "chunk_type": "table", "source_path": path}
    assert unquote(source_url(article, tmp_path)) == \
        "https://www.law.go.kr/행정규칙/식품등의부당한표시또는광고의내용기준"
    assert source_url(table, tmp_path) == "https://www.law.go.kr/LSW/flDownload.do?flSeq=7"


def test_unknown_annex_falls_back_to_document_page(tmp_path):
    path = _law(tmp_path)
    chunk = {"chunk_id": "d:B009", "chunk_type": "appendix", "source_path": path}
    assert unquote(source_url(chunk, tmp_path)) == \
        "https://www.law.go.kr/법령/식품등의표시ㆍ광고에관한법률시행령"


def test_non_law_or_missing_sources_have_no_link(tmp_path):
    pdf = _write(tmp_path, "old.json", {"document": {"title": "고시"}, "pages": []})
    assert source_url({"chunk_id": "x:PG001:S0001", "chunk_type": "guide", "source_path": pdf}, tmp_path) is None
    assert source_url({"chunk_id": "m:A001", "chunk_type": "article", "article": 1,
                       "source_path": "data/data_parsing/law/missing.json"}, tmp_path) is None


def test_casebook_and_guide_chunks_link_to_their_post(tmp_path):
    from src.retrieval.source_links import CASEBOOK_PAGES
    for path, url in CASEBOOK_PAGES.items():
        chunk = {"chunk_id": "c:PG012:S0001", "chunk_type": "case", "source_path": path, "source_page": 12}
        assert source_url(chunk, tmp_path) == url        # 원본 파일이 없어도 게시물 링크는 붙는다
        assert url.startswith(("https://www.mfds.go.kr/", "https://policy.nl.go.kr/"))


def test_enforcement_record_links_to_its_detail_page(tmp_path):
    from src.retrieval.source_links import ENFORCEMENT_PATH
    record = {"PRCSCITYPOINT_BSSHNM": "업체", "DSPSDTLS_SEQ": "4640624"}
    chunk = {"chunk_id": "e:R000001", "chunk_type": "case", "source_path": ENFORCEMENT_PATH,
             "text": json.dumps(record, ensure_ascii=False)}
    assert source_url(chunk, tmp_path) == \
        "https://www.foodsafetykorea.go.kr/layer/administMeasureDetail.do?seq=4640624"
    for text in ("깨진 본문", json.dumps({"DSPSDTLS_SEQ": ""}), None):
        assert source_url(dict(chunk, text=text), tmp_path) is None


def test_ingredient_files_link_to_foodsafetykorea_post(tmp_path):
    base = "data/data_parsing/01_건강기능식품/원본 데이터/기능성원료-20261123T031711Z-1-001/원료별정보/"
    chunk = {"chunk_id": "g:PG001:S0001", "chunk_type": "guide", "source_path": base + "기능성원료/1048719_2-6 녹차추출물.txt"}
    assert source_url(chunk, tmp_path) == ("https://www.foodsafetykorea.go.kr/portal/board/boardDetail.do"
                                           "?menu_no=2660&menu_grp=MENU_NEW01&bbs_no=bbs987&ntctxt_no=1048719")
    old = dict(chunk, source_path=base + "개별인정원료/21523_건강기능식품 기능성 원료 소비자 리포트_저분자콜라겐펩타이드.txt")
    assert source_url(old, tmp_path) is None                # 옛 다섯 자리 번호는 게시물이 열리지 않는다


def test_casebooks_link_to_direct_pdf_download():
    from src.retrieval.source_links import CASE_DIR, CASEBOOK_PAGES
    for name in ("20220406_온라인_식품·건강기능식품·의약외품·화장품_분야_부당광고_사례집-웹게시용(표지수정).json",
                 "합본_식품_등_온라인_부당광고_사례집.json"):
        url = CASEBOOK_PAGES[CASE_DIR + name]
        assert "/down.do?" in url and url.endswith("file_seq=1")   # 게시물 화면이 아니라 첨부 PDF
