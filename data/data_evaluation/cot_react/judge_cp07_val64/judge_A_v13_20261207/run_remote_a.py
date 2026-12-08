"""조건 A만 원격 vLLM(.env의 AGENT_MODEL_BASE_URL)으로 실행. 채점은 evaluate_cp08_conditions.run_conditions 그대로.

사용: uv run python tmp/judge_A_v13_20261207/run_remote_a.py <dataset_dir> <labels_dir> <schema> <out_dir>
"""
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from scripts.evaluate_cp08_conditions import run_conditions
from src.model.runpod import eval_judge_vllm as engine

load_dotenv(".env")
# 프록시가 urllib 기본 User-Agent를 403으로 막는다. 헤더만 바꾸고 요청 본문은 그대로.
_orig_auth = engine.auth_headers
engine.auth_headers = lambda key: {**_orig_auth(key), "User-Agent": "cp08-eval/1.0"}
dataset_dir, labels_dir, schema_path, out_dir = map(Path, sys.argv[1:5])
base_url = os.environ["AGENT_MODEL_BASE_URL"].rstrip("/")
api_key = os.environ.get("AGENT_MODEL_API_KEY", "")
model = "qwen25-base"
engine.require_served_model(base_url, model, api_key=api_key)
state = {"alias": model, "remote": True, "baseRevision": "a09a35458c702b33eeacc393d103063234e8bc28",
         "adapterPath": None, "note": "remote RunPod vLLM via AGENT_MODEL_BASE_URL; local process state not available"}
report = run_conditions(dataset_dir, labels_dir, out_dir, model=model,
                        schema=json.loads(schema_path.read_text(encoding="utf-8")),
                        send=engine.http_sender(base_url, api_key=api_key), conditions=["A"],
                        serving_state=state)
print(json.dumps({"overallStatus": report["overallStatus"], "out": str(out_dir)}, ensure_ascii=False))
