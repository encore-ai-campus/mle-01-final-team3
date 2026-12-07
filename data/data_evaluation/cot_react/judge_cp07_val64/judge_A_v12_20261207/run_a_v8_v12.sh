#!/usr/bin/env bash
# 같은 서버에서 A(v8 대조) -> A(v12)를 연달아 실행. 팀원 패키지 폴더 안에서 실행한다.
set -euo pipefail
cd "$(dirname "$0")"
sha256sum -c SHA256SUMS_v12.txt
export CP08_SERVER_STATE="${CP08_SERVER_STATE:-logs/vllm-active.json}"
TAG="${TAG:-$(date -u +%m%d-%H%M)}"
bash run_cp08.sh serve-base
bash run_cp08.sh status-serve
# 1) v8 대조: 팀원 패키지 원본 입력 그대로
CP08_RESULT_TAG="${TAG}-v8ctl" bash run_cp08.sh eval-a qwen25-base
# 2) v12: A 입력만 v12 검색 결과로 바꾼 폴더
python3 -m scripts.evaluate_cp08_conditions \
  --dataset-dir experiment_conditions_v12 --labels-dir evaluation_labels \
  --out-dir "results/${TAG}-v12-qwen25-base-A" --model qwen25-base \
  --schema prediction_schema.json --server-state "$CP08_SERVER_STATE" --conditions A
bash run_cp08.sh stop-serve
echo "done: results/${TAG}-v8ctl-qwen25-base-A  results/${TAG}-v12-qwen25-base-A"
