"""Agent 모델 호출 점검 스크립트(scripts/check_agent_model.py)가 운영 호출로 판정하고, 인증 문제를 알려 주는지."""

import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_agent_model", ROOT / "scripts" / "check_agent_model.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

LAW = "law:7d237411cc7cb62e:A008:P001:I003"  # 천연벌꿀 고정 근거의 법령 (허용 코드 3)


def fake_vllm(server_key, answer, seen):
    def handler(request):
        if server_key and request.headers.get("Authorization") != f"Bearer {server_key}":
            return httpx.Response(401, json={"error": "Unauthorized"})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen25-base"}]})
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]})
    return httpx.MockTransport(handler)


def run(monkeypatch, tmp_path, server_key, client_key, answer=None, *extra):
    answer = answer or {"sentenceId": "s1", "decision": "UNSUITABLE", "violationCode": "3",
                        "rationale": "일반 식품을 질병 예방·치료 효과가 있는 것처럼 표현", "evidenceIds": [LAW], "caseIds": []}
    seen = []
    real_client = httpx.Client
    monkeypatch.setattr(C.httpx, "Client", lambda **kw: real_client(transport=fake_vllm(server_key, answer, seen), **kw))
    env = tmp_path / ".env"
    env.write_text(f"AGENT_MODEL_BASE_URL=http://vllm/v1\nAGENT_MODEL_NAME=qwen25-base\nAGENT_MODEL_API_KEY={client_key}\n",
                   encoding="utf-8")
    for name in ("AGENT_MODEL_BASE_URL", "AGENT_MODEL_NAME", "AGENT_MODEL_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "argv", ["check_agent_model.py", "--env-file", str(env), *extra])
    return C.main(), seen


def test_judges_the_fixed_snapshot_with_the_production_request(monkeypatch, tmp_path, capsys):
    out = tmp_path / "result.json"
    code, seen = run(monkeypatch, tmp_path, "pod-key", "pod-key", None, "--repeat", "2", "--out", str(out))
    printed = capsys.readouterr().out
    assert code == 0 and len(seen) == 2
    assert seen[0]["model"] == "qwen25-base" and seen[0]["response_format"]["type"] == "json_schema"  # 운영 judge_with_http 요청
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["succeeded"] == 2 and saved["sameResultEveryCall"] and saved["auth"].startswith("적용됨")
    first = saved["results"][0]
    assert first == {"runStatus": "SUCCEEDED", "decision": "UNSUITABLE", "violationCode": "3",
                     "sources": [first["sources"][0]], "referenceCases": first["referenceCases"]}
    assert 1 <= len(first["referenceCases"]) <= 2  # 모델이 사례를 고르지 않아도 Agent가 검색된 사례를 붙인다
    assert "pod-key" not in printed and "pod-key" not in out.read_text(encoding="utf-8")  # 키 값은 남기지 않는다


def test_wrong_key_stops_before_judging(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="HTTP 401"):
        run(monkeypatch, tmp_path, "pod-key", "old-key")


def test_an_answer_production_rejects_fails_the_check(monkeypatch, tmp_path):
    wrong_code = {"sentenceId": "s1", "decision": "UNSUITABLE", "violationCode": "1-다",  # 근거가 허용하지 않는 코드
                  "rationale": "x", "evidenceIds": [LAW], "caseIds": []}
    code, seen = run(monkeypatch, tmp_path, "", "", wrong_code)
    assert code == 1 and len(seen) == 1
