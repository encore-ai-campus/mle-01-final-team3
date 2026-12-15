import os
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.check_env_duplicates import describe, find_duplicates, main

SCRIPT = Path("src/model/runpod/team_serving.sh")
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="bash가 없음")


def _run(args, tmp_path, **env):
    base = {k: v for k, v in os.environ.items() if k not in ("VLLM_API_KEY", "RUNPOD_POD_ID")}
    base.update(TEAM_SERVING_DIR=str(tmp_path / "ts"), **env)
    return subprocess.run([BASH, str(SCRIPT), *args], capture_output=True, text=True, env=base, timeout=60, encoding="utf-8")


@needs_bash
def test_script_syntax_help_and_proxy_url(tmp_path):
    assert subprocess.run([BASH, "-n", str(SCRIPT)]).returncode == 0
    assert "alias qwen25-base" in _run(["help"], tmp_path).stdout
    assert _run(["proxy-url"], tmp_path, RUNPOD_POD_ID="abc123").stdout.strip() == "https://abc123-8000.proxy.runpod.net/v1"


@needs_bash
def test_start_refuses_external_host_without_key_and_touches_nothing(tmp_path):
    result = _run(["start"], tmp_path)
    assert result.returncode == 2 and "VLLM_API_KEY" in result.stderr
    assert not (tmp_path / "ts" / "logs").exists()


@needs_bash
def test_save_key_writes_private_file_without_printing_the_value(tmp_path):
    secret = "test-key-value-1234567890"
    first = _run(["save-key"], tmp_path, VLLM_API_KEY=secret)
    assert first.returncode == 0 and secret not in first.stdout + first.stderr
    key_file = tmp_path / "ts" / "serving.env"
    assert secret in key_file.read_text(encoding="utf-8")
    if os.name != "nt":
        assert oct(key_file.stat().st_mode & 0o777) == "0o600"
    again = _run(["save-key"], tmp_path, VLLM_API_KEY="other-key-value")  # 기존 키 보존
    assert again.returncode != 0 and secret in key_file.read_text(encoding="utf-8")


@needs_bash
def test_environment_key_takes_priority_over_key_file(tmp_path):
    ts = tmp_path / "ts"
    ts.mkdir()
    (ts / "serving.env").write_text("export VLLM_API_KEY=file-key-value\n", encoding="utf-8")
    env_result = _run(["check"], tmp_path, VLLM_API_KEY="env-key-value")
    assert "환경 변수 VLLM_API_KEY" in env_result.stdout
    file_result = _run(["check"], tmp_path)
    assert "키 파일" in file_result.stdout and "file-key-value" not in file_result.stdout + file_result.stderr


def test_env_duplicates_detected_without_values():
    text = "A=1\n# B=1\nB=2\nAGENT_MODEL_BASE_URL=http://127.0.0.1:18000/v1\nAGENT_MODEL_API_KEY=abc\nAGENT_MODEL_BASE_URL=https://pod-8000.proxy.runpod.net/v1\n"
    duplicates = find_duplicates(text)
    assert list(duplicates) == ["AGENT_MODEL_BASE_URL"]
    assert [n for n, _ in duplicates["AGENT_MODEL_BASE_URL"]] == [4, 6]
    assert describe("AGENT_MODEL_API_KEY", "abc", True) == "<비밀 값, 출력하지 않음>"
    assert describe("AGENT_MODEL_BASE_URL", "https://pod-8000.proxy.runpod.net/v1", False).startswith("<값 ")


def test_env_duplicate_cli_exit_codes_and_no_secret_in_output(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("AGENT_MODEL_API_KEY=s3cret-one\nAGENT_MODEL_API_KEY=s3cret-two\n", encoding="utf-8")
    assert main(["--env-file", str(env)]) == 1
    out = capsys.readouterr().out
    assert "s3cret" not in out and "AGENT_MODEL_API_KEY" in out
    env.write_text("A=1\nB=2\n", encoding="utf-8")
    assert main(["--env-file", str(env)]) == 0


def _adapter(tmp_path, base="/workspace/x/models/qwen25-7b/rev", sums=True):
    adapter = tmp_path / "ts" / "adapters" / "adguard-judge-v2"
    adapter.mkdir(parents=True)
    (adapter / "adapter_config.json").write_text(f'{{"base_model_name_or_path": "{base}"}}', encoding="utf-8")
    (adapter / "adapter_model.safetensors").write_bytes(b"weights")
    if sums:
        subprocess.run([BASH, "-c", "sha256sum adapter_config.json adapter_model.safetensors > SHA256SUMS"], cwd=adapter, check=True)
    return adapter


@needs_bash
def test_check_reports_adapter_and_hash_match(tmp_path):
    _adapter(tmp_path)
    out = _run(["check"], tmp_path).stdout
    assert "어댑터: adguard-judge-v2 있음" in out and "SHA256SUMS 일치" in out


@needs_bash
def test_check_flags_adapter_hash_mismatch_and_wrong_base(tmp_path):
    adapter = _adapter(tmp_path)
    (adapter / "adapter_model.safetensors").write_bytes(b"changed")
    assert "해시가 SHA256SUMS와 다릅니다" in _run(["check"], tmp_path).stdout
    shutil.rmtree(adapter)
    _adapter(tmp_path, base="/models/qwen3-8b/rev", sums=False)
    assert "기본 모델이 qwen25-7b가 아닙니다" in _run(["check"], tmp_path).stdout


@needs_bash
def test_check_without_adapter_or_switched_off_serves_base_only(tmp_path):
    assert "어댑터: 폴더 없음" in _run(["check"], tmp_path).stdout
    _adapter(tmp_path)
    assert "어댑터: 끔" in _run(["check"], tmp_path, TEAM_SERVING_ADAPTER="off").stdout
