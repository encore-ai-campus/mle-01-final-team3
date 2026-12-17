"""근거 원문 PDF 쪽 찾기 (POST /source-pdf)."""

from app.reviews import source_pdf

LAW_PDF = "https://www.law.go.kr/LSW/flDownload.do?flSeq=1"


def _fake(monkeypatch, pages):
    source_pdf._cache.clear()
    monkeypatch.setattr(source_pdf, "_fetch", lambda url: b"%PDF-1.4 fake")
    monkeypatch.setattr(source_pdf, "_pages_text", lambda body: [source_pdf._normalize(text) for text in pages])


def test_find_page_ignores_spacing_and_symbols():
    pages = [source_pdf._normalize(text) for text in ["1. 질병의 예방·치료", "사. 조제유류: 모유와 동등하거나 우수하다는 표현", "기타"]]
    assert source_pdf.find_page(pages, "사. 조제유류 : 모유와 동등하거나\n우수하다는 표현") == 2
    assert source_pdf.find_page(pages, "전혀 없는 문장입니다만") is None


def test_returns_pdf_with_found_page(monkeypatch, mkt):
    _fake(monkeypatch, ["첫 쪽", "둘째 쪽", "다. 감사장·체험기 등을 이용하는 광고"])
    response = mkt.post("/api/v1/source-pdf", json={"url": LAW_PDF, "text": "감사장·체험기 등을 이용하는 광고"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["x-source-page"] == "3"
    assert response.content.startswith(b"%PDF")


def test_given_page_skips_search(monkeypatch, mkt):
    _fake(monkeypatch, ["아무 글"])
    response = mkt.post("/api/v1/source-pdf", json={"url": "https://www.mfds.go.kr/brd/m_218/down.do?seq=1", "page": 45})
    assert response.headers["x-source-page"] == "45"


def test_not_found_returns_empty_page(monkeypatch, mkt):
    _fake(monkeypatch, ["다른 내용"])
    response = mkt.post("/api/v1/source-pdf", json={"url": LAW_PDF, "text": "이 문장은 어디에도 없다"})
    assert response.status_code == 200
    assert response.headers["x-source-page"] == ""


def test_rejects_other_sites(mkt):
    for url in ["https://example.com/a.pdf", "http://www.law.go.kr/a.pdf", "https://law.go.kr.evil.com/a.pdf"]:
        response = mkt.post("/api/v1/source-pdf", json={"url": url})
        assert response.status_code == 400, url


def test_requires_login(client):
    assert client.post("/api/v1/source-pdf", json={"url": LAW_PDF}).status_code == 401
