import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.supervisor.fixed_review import FAILURES, Prediction, judge_with_http, model_messages
from src.supervisor.main import create_app
from src.supervisor.review_jobs import ReviewJobStore
from src.supervisor.review_worker import run_one
from tests.helpers import API, INTERNAL, detail, new_review, run_of


SNAPSHOT = Path(__file__).resolve().parents[3] / "data/agent_contract/natural_honey_fixed_evidence.json"


def enqueue(mkt, agent, agent_db):
    request = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["request"]
    review_id, run_id = new_review(mkt, **request)
    store = ReviewJobStore(agent_db)
    with TestClient(create_app(store, "agent-test")) as intake:
        accepted = intake.post(
            f"{INTERNAL}/review-jobs", json=agent.last(), headers={"Authorization": "Bearer agent-test"}
        )
    assert accepted.status_code == 202
    return review_id, run_id, store


def test_fixed_honey_case_reaches_the_backend_report(mkt, agent, agent_http, agent_db):
    review_id, run_id, store = enqueue(mkt, agent, agent_db)
    received = []

    def model_response(request):
        sent = json.loads(request.content)
        # 운영 호출은 학습 데이터용 model_messages와 같은 메시지를 보낸다
        assert sent["messages"] == model_messages("면역력 강화, 피로회복", "GENERAL_FOOD", received[-1])
        model_input = json.loads(sent["messages"][-1]["content"])
        assert model_input["text"] == "면역력 강화, 피로회복"
        assert model_input["asOfDate"] == "2026-04-14"
        assert model_input["evidence"][0]["kind"] == "LAW"
        assert model_input["evidence"][0]["allowedCodes"] == ["3"]
        result = {
            "sentenceId": "s1", "decision": "UNSUITABLE", "violationCode": "3",
            "rationale": "일반식품에 건강기능식품으로 인식될 수 있는 기능성 표현을 사용했습니다.",
            "evidenceIds": ["law:7d237411cc7cb62e:A008:P001:I003"],
            "caseIds": ["case:e25157ee2a78cbf1:R005006"],
        }
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}]})

    with httpx.Client(transport=httpx.MockTransport(model_response)) as model:
        def judge(job, search):
            received.append(search)
            return judge_with_http(model, "http://model.invalid/v1", "test-judge", job, search)

        def notify(identifier, payload):
            response = agent_http.post(f"{INTERNAL}/review-runs/{identifier}/completion", json=payload)
            assert response.status_code == 200, response.text

        assert run_one(store, run_id, SNAPSHOT, judge, notify)
        assert not run_one(store, run_id, SNAPSHOT, judge, notify)

    report = detail(mkt, review_id)["report"]
    finding = report["findings"][0]
    assert report["decision"] == "UNSUITABLE"
    assert finding["violationCode"] == "3"
    assert finding["sources"][0]["reference"] == "제8조제1항제3호"
    assert finding["sources"][0]["chunkId"] == "7d237411cc7cb62e:A008:P001:I003"
    assert finding["sources"][0]["evidenceId"] == "law:7d237411cc7cb62e:A008:P001:I003"
    assert finding["sources"][0]["documentVersion"] == "법률 제20826호"
    assert finding["referenceCases"][0]["caseRef"] == "e25157ee2a78cbf1:R005006"


ADAPTER_RECORD = Path(__file__).resolve().parents[3] / "data/data_evaluation/retrieval_poc_runs/search_evidence_adapter_Q01_20261201.json"


def test_live_search_result_reaches_the_backend_report(mkt, agent, agent_http, agent_db):
    """워커 --search live 경로: 검색기 응답(§11) → 판정 → 백엔드 보고서. 검색기는 실제 어댑터 응답 기록으로 대신한다."""
    review_id, run_id, store = enqueue(mkt, agent, agent_db)
    recorded = json.loads(ADAPTER_RECORD.read_text(encoding="utf-8"))["response"]

    def search(request):
        assert request["claim"]["text"] == "면역력 강화, 피로회복"
        assert request["searchTargets"] == ["LEGAL_PROVISION", "REFERENCE_CASE"]
        return {**recorded, "asOfDate": request["asOfDate"]}

    def judge(job, evidence):
        assert evidence.results[0].allowed_codes == ["3"]  # 법 제8조제1항제3호 → Agent가 붙인 코드 후보
        return Prediction(sentenceId="s1", decision="UNSUITABLE", violationCode="3", rationale="기능성 표현",
                          evidenceIds=[evidence.results[0].result_id], caseIds=[])

    def notify(identifier, payload):
        assert agent_http.post(f"{INTERNAL}/review-runs/{identifier}/completion", json=payload).status_code == 200

    assert run_one(store, run_id, None, judge, notify, search)
    finding = detail(mkt, review_id)["report"]["findings"][0]
    assert finding["violationCode"] == "3"
    assert finding["sources"][0]["chunkId"] == "7d237411cc7cb62e:A008:P001:I003"
    assert finding["sources"][0]["evidenceId"] == "law:7d237411cc7cb62e:A008:P001:I003"


@pytest.mark.parametrize(("mode", "error_code"), [
    ("missing_file", "SEARCH_FAILED"),
    ("no_match", "NO_EVIDENCE"),
    ("model_timeout", "MODEL_FAILED"),
    ("bad_model_url", "MODEL_FAILED"),
])
def test_fixed_review_failures_reach_backend_as_distinct_codes(mkt, agent, agent_http, agent_db, tmp_path, mode, error_code):
    review_id, run_id, store = enqueue(mkt, agent, agent_db)
    snapshot = tmp_path / "response.json"
    if mode != "missing_file":
        data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        if mode == "no_match":
            data.update(status="NO_MATCH", targetStatuses={"LEGAL_PROVISION": "NO_MATCH"}, results=[])
        snapshot.write_text(json.dumps(data), encoding="utf-8")

    def judge(job, evidence):
        if mode == "bad_model_url":
            with httpx.Client() as model:
                return judge_with_http(model, "http://model.invalid:invalid/v1", "test-judge", job, evidence)
        assert mode == "model_timeout"
        raise httpx.ReadTimeout("test timeout")

    def notify(identifier, payload):
        assert agent_http.post(f"{INTERNAL}/review-runs/{identifier}/completion", json=payload).status_code == 200

    assert run_one(store, run_id, snapshot, judge, notify)
    execution = run_of(mkt, run_id)
    assert execution["runStatus"] == "FAILED"
    assert execution["error"]["code"] == error_code
    # 화면 문구와 재시도 여부는 설계서 7장 실패 코드 표 그대로
    assert (execution["error"]["message"], execution["error"]["retryable"]) == FAILURES[error_code]
    assert detail(mkt, review_id)["report"] is None


def test_callback_retry_reuses_the_saved_result_without_calling_the_model_again(mkt, agent, agent_http, agent_db):
    _, run_id, store = enqueue(mkt, agent, agent_db)

    def judge(job, search):
        raise httpx.ReadTimeout("test timeout")

    def interrupted(identifier, payload):
        raise httpx.ConnectError("test connection error")

    with pytest.raises(httpx.ConnectError):
        run_one(store, run_id, SNAPSHOT, judge, interrupted)
    first_result = store.pending_completion(run_id)
    assert first_result["error"]["code"] == "MODEL_FAILED"

    def unused_model(job, search):
        pytest.fail("A completion retry must not rerun the model.")

    def notify(identifier, payload):
        assert payload == first_result
        assert agent_http.post(f"{INTERNAL}/review-runs/{identifier}/completion", json=payload).status_code == 200

    restarted_store = ReviewJobStore(agent_db)
    assert run_one(restarted_store, run_id, SNAPSHOT, unused_model, notify)
    assert restarted_store.pending_completion(run_id) is None


def test_callback_rejection_records_invalid_model_output(mkt, agent, agent_http, agent_db, tmp_path):
    review_id, run_id, store = enqueue(mkt, agent, agent_db)
    data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    data["results"][0]["allowedCodes"] = ["UNKNOWN_CODE"]
    snapshot = tmp_path / "outdated_codes.json"
    snapshot.write_text(json.dumps(data), encoding="utf-8")

    def judge(job, search):
        return Prediction(
            sentenceId="s1", decision="UNSUITABLE", violationCode="UNKNOWN_CODE", rationale="판정 이유",
            evidenceIds=[search.results[0].result_id], caseIds=[],
        )

    response_codes = []

    def notify(identifier, payload):
        path = f"{INTERNAL}/review-runs/{identifier}/completion"
        response = agent_http.post(path, json=payload)
        response_codes.append(response.status_code)
        httpx.Response(response.status_code, request=httpx.Request("POST", f"http://testserver{path}")).raise_for_status()

    assert run_one(store, run_id, snapshot, judge, notify)
    assert response_codes == [422, 200]
    assert run_of(mkt, run_id)["error"]["code"] == "INVALID_MODEL_OUTPUT"
    assert detail(mkt, review_id)["report"] is None
    assert store.pending_completion(run_id) is None
