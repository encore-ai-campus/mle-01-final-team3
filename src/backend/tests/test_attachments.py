"""첨부 파일: 올리기, 검토 건 연결, 직원 권한별 내려받기."""

from fastapi.testclient import TestClient

from app.main import app
from tests.helpers import API, finish

PDF = b"%PDF-1.4 test"


def upload(c, name="근거자료.pdf", data=PDF):
    return c.post(f"{API}/attachments", files={"file": (name, data)}, data={"purpose": "AD_COPY"})


def test_upload_and_attach_to_review_without_sending_file_to_agent(mkt, legal, agent, agent_http):
    r = upload(mkt)
    assert r.status_code == 201
    att = r.json()
    assert att["filename"] == "근거자료.pdf" and att["size"] == len(PDF)

    rv = mkt.post(f"{API}/reviews", json={"title": "첨부 광고", "productCategory": "GENERAL_FOOD", "channel": "SNS", "text": "문구",
                                         "attachmentIds": [att["attachmentId"]]})  # fmt: skip
    assert rv.status_code == 202
    assert agent.last()["attachments"] == []
    review_id, run_id = rv.json()["reviewId"], rv.json()["runId"]
    expected = [{"attachmentId": att["attachmentId"], "filename": "근거자료.pdf", "size": len(PDF)}]
    assert mkt.get(f"{API}/reviews/{review_id}").json()["attachments"] == expected

    url = f"{API}/attachments/{att['attachmentId']}"
    assert TestClient(app).get(url).status_code == 401
    assert legal.get(url).status_code == 404  # 법무 제출 전에는 법무팀에 공개하지 않음
    got = mkt.get(url)
    assert got.status_code == 200 and got.content == PDF
    assert got.headers["content-type"] == "application/pdf"

    finish(agent_http, run_id, review_id, "SUITABLE")
    submission_id = mkt.get(f"{API}/reviews/{review_id}").json()["legal"]["submissionId"]
    assert legal.get(f"{API}/legal-submissions/{submission_id}").json()["attachments"] == expected
    assert legal.get(url).content == PDF


def test_unlinked_attachment_cannot_be_downloaded(mkt, legal):
    attachment_id = upload(mkt).json()["attachmentId"]
    url = f"{API}/attachments/{attachment_id}"
    assert mkt.get(url).status_code == 404
    assert legal.get(url).status_code == 404


def test_unsupported_type_415(mkt):
    r = upload(mkt, "image.png")
    assert r.status_code == 415 and r.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"


def test_filename_over_255_is_422(mkt):
    r = upload(mkt, "가" * 252 + ".pdf")  # 256자
    assert r.status_code == 422
    assert r.json()["error"]["fieldErrors"] == [{"field": "filename", "code": "INVALID"}]
    assert upload(mkt, "가" * 251 + ".pdf").status_code == 201  # 255자


def test_file_over_10mb_413(mkt):
    r = upload(mkt, "big.pdf", b"0" * (10 * 1024 * 1024 + 1))
    assert r.status_code == 413 and r.json()["error"]["code"] == "ATTACHMENT_LIMIT_EXCEEDED"


def test_total_over_10mb_413(mkt):
    a = upload(mkt, "a.pdf", b"0" * (6 * 1024 * 1024)).json()["attachmentId"]
    b = upload(mkt, "b.pdf", b"0" * (6 * 1024 * 1024)).json()["attachmentId"]
    r = mkt.post(f"{API}/reviews", json={"title": "t", "productCategory": "GENERAL_FOOD", "channel": "SNS", "text": "x",
                                        "attachmentIds": [a, b]})  # fmt: skip
    assert r.status_code == 413


def test_unknown_or_foreign_or_used_attachment_422(mkt, mkt_b):
    mine = upload(mkt).json()["attachmentId"]
    other = upload(mkt_b).json()["attachmentId"]
    body = {"title": "t", "productCategory": "GENERAL_FOOD", "channel": "SNS", "text": "x"}
    r = mkt.post(f"{API}/reviews", json={**body, "attachmentIds": [mine, other, "att_none"]})
    assert r.status_code == 422
    assert [e["field"] for e in r.json()["error"]["fieldErrors"]] == ["attachmentIds[1]", "attachmentIds[2]"]

    assert mkt.post(f"{API}/reviews", json={**body, "attachmentIds": [mine]}).status_code == 202
    r = mkt.post(f"{API}/reviews", json={**body, "attachmentIds": [mine]})  # 이미 다른 검토 건에 붙음
    assert r.status_code == 422
