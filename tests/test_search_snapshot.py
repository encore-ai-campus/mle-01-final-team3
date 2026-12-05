"""최초 검색 응답 저장·재생과 1회 보완 검색 요청 (검색 모델·색인 없이)."""

import json
from datetime import date

import pytest

from src.retrieval.evidence_contract import SearchResult
from src.retrieval.search_snapshot import (
    SMOKE_NOTICE, ReplaySearch, SnapshotMiss, merge_supplementary, read_jsonl, snapshot_record,
    supplementary_request, supplementary_search, write_jsonl,
)
from src.supervisor.fixed_review import Prediction
from src.supervisor.retrieval_evidence import evaluate_with_search, retrieval_request
from src.supervisor.review_jobs import ReviewJob

INDEX = "bm25-test+dense-test"


def make_job(**overrides) -> ReviewJob:
    data = {"schemaVersion": "1.0", "runId": "run_snap", "reviewId": "revw_snap", "stage": "AI_SCREENING",
            "title": "스냅샷", "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE",
            "mainIngredients": [], "text": "면역력 강화, 피로회복", "attachments": []}
    return ReviewJob.model_validate({**data, **overrides})


def evidence(chunk_id, target="LEGAL_PROVISION", score=0.5):
    quote = f"{chunk_id} 원문"
    return {"evidenceId": None, "evidenceType": target, "documentId": chunk_id.split(":")[0], "chunkId": chunk_id,
            "documentTitle": "식품 등의 표시ㆍ광고에 관한 법률", "documentVersion": None,
            "citation": "제8조 제1항 제3호" if target == "LEGAL_PROVISION" else None, "quote": quote,
            "quoteStartOffset": 0, "quoteEndOffset": len(quote),
            "source": {"url": None, "path": "data/x.json", "page": None, "span": "제8조 제1항 제3호"},
            "effectiveFrom": None, "effectiveTo": None, "temporalStatus": "IN_FORCE", "applicability": "UNVERIFIED",
            "conditions": [], "score": {"retrieval": score, "rerank": None}}


def response(request, results, failed=()):
    statuses = {}
    for target in request["searchTargets"]:
        count = sum(r["evidenceType"] == target for r in results)
        statuses[target] = ({"status": "FAILED", "count": 0, "failure": {"code": "TIMEOUT", "message": "t", "retryable": True}}
                            if target in failed else {"status": "FOUND" if count else "NO_MATCH", "count": count, "failure": None})
    return {"schemaVersion": "1.0", "requestId": request["requestId"], "sentenceId": "s1", "status": "FOUND",
            "asOfDate": request["asOfDate"], "datePolicy": request["datePolicy"], "indexVersion": INDEX,
            "targetStatuses": statuses, "results": results, "failure": None}


class FakeSearch:
    def __init__(self, by_k):
        self.calls = []
        self.by_k = by_k

    def __call__(self, request):
        self.calls.append(request)
        k = request["topK"].get("LEGAL_PROVISION", 0)
        laws = [evidence(f"law:{i}") for i in self.by_k[:k]]
        cases = [evidence(f"case:{i}", "REFERENCE_CASE") for i in range(request["topK"].get("REFERENCE_CASE", 0))]
        return response(request, laws + cases)


def test_snapshot_is_lossless_and_replays_into_the_same_judge_input(tmp_path):
    job, as_of = make_job(), date(2026, 12, 5)
    live = FakeSearch(list(range(20)))
    request = retrieval_request(job, as_of)
    returned = SearchResult.model_validate(live(request))  # search_evidence()가 돌려주는 객체
    record = snapshot_record("S1", request, returned, smoke_test=True)
    path = tmp_path / "initial_search.jsonl"
    write_jsonl(path, [record])
    with pytest.raises(FileExistsError):
        write_jsonl(path, [record])
    loaded = read_jsonl(path)
    assert loaded[0]["notice"] == SMOKE_NOTICE and loaded[0]["response"] == returned.model_dump(mode="json")
    assert SearchResult.model_validate(loaded[0]["response"]).model_dump(mode="json") == loaded[0]["response"]

    seen = {}

    def judge(_job, search):
        seen.setdefault("inputs", []).append(search.model_dump(mode="json", by_alias=True))
        return Prediction(sentenceId="s1", decision="SUITABLE", violationCode=None, rationale="r",
                          evidenceIds=[], caseIds=[])

    replay = ReplaySearch(loaded)
    evaluate_with_search(job, live, judge, as_of)
    for _condition in "ABCD":
        evaluate_with_search(job, replay, judge, as_of)
    assert replay.misses == [] and replay.calls == 4
    assert all(item == seen["inputs"][0] for item in seen["inputs"])


def test_replay_refuses_a_changed_request(tmp_path):
    job = make_job()
    request = retrieval_request(job, date(2026, 12, 5))
    replay = ReplaySearch([snapshot_record("S1", request, response(request, []))])
    with pytest.raises(SnapshotMiss):
        replay(retrieval_request(job, date(2026, 12, 6)))
    assert replay.misses == ["run_snap:s1"]


def test_tampered_snapshot_is_rejected(tmp_path):
    request = retrieval_request(make_job(), date(2026, 12, 5))
    record = snapshot_record("S1", request, response(request, [evidence("law:0")]))
    record["response"]["results"].reverse()
    record["response"]["results"][0]["quote"] = "바뀐 원문"
    path = tmp_path / "s.jsonl"
    path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_jsonl(path)


def test_supplementary_request_keeps_input_policy_and_index():
    job = make_job(productCategory="HEALTH_FUNCTIONAL_FOOD", recognitionNo="2023-40")
    initial = retrieval_request(job, date(2026, 12, 5))
    first = response(initial, [evidence("law:0")])
    retry = supplementary_request(initial, first, ["LEGAL_PROVISION"])
    assert retry["requestId"] == "run_snap:s1:retry1"
    assert retry["searchTargets"] == ["LEGAL_PROVISION"] and retry["topK"] == {"LEGAL_PROVISION": 10}
    assert retry["indexVersion"] == INDEX
    for key in ("runId", "stage", "claim", "product", "filters", "asOfDate", "datePolicy"):
        assert retry[key] == initial[key]
    assert initial["requestId"] == "run_snap:s1" and "indexVersion" not in initial  # 최초 요청은 바뀌지 않는다
    with pytest.raises(ValueError):
        supplementary_request(initial, first, ["ALLOWED_PHRASE"])  # 최초 요청에 없던 대상
    with pytest.raises(ValueError):
        supplementary_request(initial, first, ["LEGAL_PROVISION"], top_k={"LEGAL_PROVISION": 3})
    with pytest.raises(ValueError):
        supplementary_request(retry, response(retry, []), ["LEGAL_PROVISION"])  # 최대 1회
    with pytest.raises(ValueError):
        supplementary_request(initial, {**first, "indexVersion": None}, ["LEGAL_PROVISION"])
    with_context = supplementary_request(initial, first, ["PRODUCT_FACT"], context="제품명 홍삼")
    assert with_context["claim"]["text"] == initial["claim"]["text"] and with_context["claim"]["context"] == "제품명 홍삼"


def test_merge_keeps_initial_order_and_appends_only_new_candidates():
    job = make_job()
    initial_request = retrieval_request(job, date(2026, 12, 5))
    search = FakeSearch([3, 1, 4, 5, 9, 2, 6, 8, 7, 0])
    first = search(initial_request)
    request, retry, merged = supplementary_search(search, initial_request, first, ["LEGAL_PROVISION"])
    assert search.calls[-1] is request and request["topK"] == {"LEGAL_PROVISION": 10}
    assert merged["results"][:len(first["results"])] == first["results"]
    added = [r["chunkId"] for r in merged["results"][len(first["results"]):]]
    assert added == ["law:2", "law:6", "law:8", "law:7", "law:0"]
    assert merged["targetStatuses"]["LEGAL_PROVISION"]["count"] == 10
    assert merged["targetStatuses"]["REFERENCE_CASE"] == first["targetStatuses"]["REFERENCE_CASE"]
    assert merged["requestId"] == first["requestId"] and merged["indexVersion"] == first["indexVersion"]
    SearchResult.model_validate(merged)


def test_failed_supplementary_target_keeps_initial_state():
    initial_request = retrieval_request(make_job(), date(2026, 12, 5))
    first = response(initial_request, [evidence("law:0")])
    retry_request = supplementary_request(initial_request, first, ["LEGAL_PROVISION"])
    merged = merge_supplementary(first, response(retry_request, [], failed={"LEGAL_PROVISION"}))
    assert merged == first
    with pytest.raises(ValueError):
        merge_supplementary(first, {**response(retry_request, []), "asOfDate": "2026-12-06"})
