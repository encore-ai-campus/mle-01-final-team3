"""조항 간 인용 REFERENCES 규칙: 같은 문서 '제N조 각 호'만, 호 청크로, 다른 법 인용은 버린다."""
from src.graph_loading.provision_references import extract_references

LAW = "data/data_parsing/law/x 시행령.json"


def chunk(cid, text, span, path=LAW):
    return {"chunk_id": cid, "document_id": cid.split(":")[0], "text": text, "source_span": span, "source_path": path}


CHUNKS = [
    chunk("x:A002", "제2조(대상) 다음 각 호의 사항", "제2조"),
    chunk("x:A002:I001", "1. 원재료", "제2조 제1호"),
    chunk("x:A002:I002", "2. 소비기한", "제2조 제2호"),
    chunk("x:A002:I002:M001", "가. 세목", "제2조 제2호 1목"),
    chunk("x:B001:R020", "다. 제2조 각 호의 사항을 표시ㆍ광고할 때 사실과 다른", "별표 1"),
    chunk("x:B001:R030", "「식품위생법」 제2조 각 호에 따른", "별표 1"),
    chunk("x:B001:R031", "법 제2조 각 호에 따른", "별표 1"),
    chunk("x:B001:R040", "제9조 각 호에 따른", "별표 1"),  # 목적지 호 청크 없음
    chunk("y:B001:R001", "제2조 각 호의 사항", "별표 1"),  # 다른 문서: x의 제2조가 아님
    chunk("z:PG1:S1", "제2조 각 호의 사항", "page 1", path="data/data_parsing/02_일반식품/z.json"),  # 법령 아님
]


def test_same_document_each_item_reference_to_item_chunks_only():
    refs = extract_references(CHUNKS)
    assert [(r["origin"], r["target"]) for r in refs] == [
        ("x:B001:R020", "x:A002:I001"), ("x:B001:R020", "x:A002:I002")]
    assert refs[0]["citation"] == "제2조 각 호" and refs[0]["document_id"] == "x"


def test_article_with_branch_number():
    chunks = [chunk("x:A021", "제21조의2 각 호의 경우", "제3조"),
              chunk("x:A020:I001", "1. 가", "제21조의2 제1호"), chunk("x:A019:I001", "1. 나", "제21조 제1호")]
    assert [r["target"] for r in extract_references(chunks)] == ["x:A020:I001"]
