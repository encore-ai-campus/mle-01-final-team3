"""OpenAI Chat Completions 요청 형식과 판정 근거 스키마."""

import json
from pathlib import Path

import httpx

from src.supervisor.fixed_review import FixedSearchResult, judge_with_http, openai_response_schema
from src.supervisor.model_http import chat_payload
from src.supervisor.review_jobs import ReviewJob


def test_openai_payload_uses_strict_root_object_and_completion_tokens():
    evidence = [
        {"id": "law-1", "kind": "LAW", "reference": "제8조", "allowedCodes": ["3"]},
        {"id": "case-1", "kind": "CASE"},
    ]
    schema = openai_response_schema(evidence)
    payload = chat_payload("https://api.openai.com/v1", "gpt-5.6-luna", [], schema, "ad_review", 1024)

    assert schema["type"] == "object"
    assert "anyOf" not in schema
    assert schema["properties"]["violationCode"]["anyOf"][0]["enum"] == ["3"]
    assert schema["properties"]["evidenceIds"]["items"]["enum"] == ["law-1"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert payload["max_completion_tokens"] == 1024
    assert "max_tokens" not in payload
    assert "temperature" not in payload


def test_local_model_payload_keeps_existing_vllm_options():
    payload = chat_payload("http://127.0.0.1:18000/v1", "qwen25-base", [], {"type": "object"}, "ad_review", 512)
    assert payload["max_tokens"] == 512
    assert payload["temperature"] == 0
    assert "strict" not in payload["response_format"]["json_schema"]


def test_openai_judge_sends_compatible_schema_without_exposing_key():
    snapshot = json.loads((Path(__file__).resolve().parents[3] / "data/agent_contract/natural_honey_fixed_evidence.json").read_text(encoding="utf-8"))
    search = FixedSearchResult.model_validate(snapshot)
    job = ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": "run-test", "reviewId": "review-test", "stage": "AI_SCREENING",
        "title": "광고", "productCategory": "GENERAL_FOOD", "channel": "SNS", "text": "건강한 광고",
    })

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        assert payload["response_format"]["json_schema"]["schema"]["type"] == "object"
        assert payload["max_completion_tokens"] == 512
        prediction = {"sentenceId": "s1", "decision": "SUITABLE", "violationCode": None,
                      "rationale": "제공된 법령 근거에서 위반 표현을 확인하지 못했습니다.", "evidenceIds": [], "caseIds": []}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(prediction)}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = judge_with_http(client, "https://api.openai.com/v1", "gpt-5.6-luna", job, search, "test-key")
    assert result.decision == "SUITABLE"
