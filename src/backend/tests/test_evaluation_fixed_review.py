"""평가셋 5건·라벨 표본 10건으로 고정 근거 연동을 확인한다. 출처: docs/백엔드/백엔드_평가셋_고정근거_연동테스트_가이드.md 3절."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.supervisor.fixed_review import Prediction
from src.supervisor.main import create_app
from src.supervisor.review_jobs import ReviewJobStore
from src.supervisor.review_worker import run_one
from tests.helpers import INTERNAL, detail, new_review, run_of

ROOT = Path(__file__).resolve().parents[3]
CHUNKS = Path(__file__).resolve().parent / "fixtures/evaluation_text_chunks.jsonl"
ANNEX = "426e03491e10c123:B001"
LAW3 = "7d237411cc7cb62e:A008:P001:I003"


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


ROWS = [r for name in ("검색_평가셋_5건.jsonl", "검색_평가셋_위반라벨_10건.jsonl")
        for r in read_jsonl(ROOT / "data/data_evaluation" / name)
        if r["record_type"] in ("search_evaluation_case", "violation_label_sample")]
POSITIVE = [r for r in ROWS if not r["hold_review"]]


def row_id(row):
    return row.get("case_id", row.get("sample_id"))


@pytest.fixture(scope="module")
def chunks():
    return {r["chunk_id"]: r for r in read_jsonl(CHUNKS)}


def snapshot_for(row, chunks):
    rid, code = row_id(row), row["violation_type_code"]
    if code == "5-나":
        law_id, citation = ANNEX + ":R025", "별표 1 제5호 나목"
    elif code in ("5-다", "5-카", "7-가"):
        item, subitem = code.split("-")
        law_id = next(cid for cid, c in chunks.items()
                      if c.get("parent_id") == ANNEX and c.get("annex_item") == item
                      and c.get("annex_subitem") == subitem)
        citation = f"별표 1 제{item}호 {subitem}목"
    elif rid in ("Q03", "L03"):
        law_id, citation = ANNEX + ":R012", "별표 1 제3호"
    else:
        law_id, citation = LAW3, "제8조제1항제3호"
    law = chunks[law_id]
    excerpt = row.get("answer", {}).get("citation", row.get("evidence_quote"))
    # 원래 정답이 법령 행이면 축약 인용문을 그대로 사용한다.
    original_id = (row["answer"]["relevant_chunk_ids"][0] if "answer" in row
                   else row["source"]["chunk_id"])
    law_quote = excerpt if original_id == law_id else law["text"]
    request = {"title": f"고정 근거 연동 {rid}", "productCategory": "GENERAL_FOOD",
               "text": row["advertisement_copy"]}
    results = [{
        "resultId": "law:" + law_id, "evidenceType": "LEGAL_PROVISION",
        "documentId": law["document_id"], "chunkId": law_id,
        "documentTitle": "식품 등의 표시·광고에 관한 법률 시행령" if law_id.startswith(ANNEX)
                         else "식품 등의 표시·광고에 관한 법률",
        "citation": citation, "quote": law_quote, "allowedCodes": [code],
        "source": {"page": law.get("source_page"), "span": law.get("source_span")},
    }]
    statuses = {"LEGAL_PROVISION": "FOUND"}
    # 사례집·행정처분 원문은 법령이 아니라 참고 사례로 전달한다.
    if original_id.startswith(("fc1959b68d6d1e90:", "e25157ee2a78cbf1:")):
        case = chunks[original_id]
        results.append({
            "resultId": "case:" + original_id, "evidenceType": "REFERENCE_CASE",
            "documentId": case["document_id"], "chunkId": original_id,
            "documentTitle": "평가 표본의 사례집 또는 행정처분 사례",
            "quote": excerpt,
            "source": {"page": case.get("source_page"), "span": case.get("source_span")},
        })
        statuses["REFERENCE_CASE"] = "FOUND"
    return {"schemaVersion": "1.0", "request": request, "asOfDate": "2026-12-01",
            "status": "FOUND", "targetStatuses": statuses, "results": results}


@pytest.mark.parametrize("row", POSITIVE, ids=row_id)
def test_fixed_sample_round_trip(row, chunks, mkt, agent, agent_http, agent_db, tmp_path):
    snapshot = snapshot_for(row, chunks)
    review_id, run_id = new_review(mkt, **snapshot["request"])
    store = ReviewJobStore(agent_db)
    with TestClient(create_app(store, "agent-test")) as intake:
        accepted = intake.post(f"{INTERNAL}/review-jobs", json=agent.last(),
                               headers={"Authorization": "Bearer agent-test"})
    assert accepted.status_code == 202, accepted.text
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")

    def judge(job, search):
        assert job.text == row["advertisement_copy"]
        return Prediction(
            sentenceId="s1", decision="UNSUITABLE", violationCode=row["violation_type_code"],
            rationale=f"{row_id(row)} 고정 응답의 저장·조회 연동 확인",
            evidenceIds=[e.result_id for e in search.results if e.evidence_type == "LEGAL_PROVISION"],
            caseIds=[e.result_id for e in search.results if e.evidence_type == "REFERENCE_CASE"],
        )

    def notify(identifier, payload):
        response = agent_http.post(f"{INTERNAL}/review-runs/{identifier}/completion", json=payload)
        response.raise_for_status()
        assert response.status_code == 200

    assert run_one(store, run_id, path, judge, notify)
    assert not run_one(store, run_id, path, judge, notify)
    assert run_of(mkt, run_id)["runStatus"] == "SUCCEEDED"
    result = detail(mkt, review_id)
    saved = result["report"]["findings"][0]
    assert saved["text"] == row["advertisement_copy"]
    assert saved["violationCode"] == row["violation_type_code"]
    assert result["report"]["decision"] == "UNSUITABLE"
    assert result["report"]["version"] == 1
    assert result["legal"] is None
    law = snapshot["results"][0]
    assert saved["sources"][0]["chunkId"] == law["chunkId"]
    assert saved["sources"][0]["lawText"] == law["quote"]
    assert saved["sources"][0]["sourceSpan"] == law["source"]["span"]
    expected_cases = [e["chunkId"] for e in snapshot["results"] if e["evidenceType"] == "REFERENCE_CASE"]
    assert [c["caseRef"] for c in saved["referenceCases"]] == expected_cases
