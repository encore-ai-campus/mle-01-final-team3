#!/usr/bin/env bash
# RunPod Pod에서 판정 모델 Baseline 측정과 LoRA 학습을 실행한다 (파인튜닝 가이드 10.3~10.5절).
#
# 올릴 파일(같은 폴더): run.sh train_judge.py eval_judge.py codes.py source-commit.txt
#   eval-oracle.jsonl eval-retrieved.jsonl (학습 시 train.jsonl validation.jsonl도)
# 사용:   bash run.sh <명령> [인자]
#   setup                  환경·패키지 고정, GPU 확인 (처음 한 번. Pod를 다시 만들면 다시)
#   model                  기본 모델(Qwen2.5-7B-Instruct) 커밋 고정 후 내려받기
#   baseline oracle|retrieved     기본 모델 평가. 결과: results/qwen25-base-<종류>-v1
#   smoke                  2스텝 학습으로 학습 경로·저장 확인
#   train                  LoRA 본 학습
#   eval-adapter oracle|retrieved 학습한 어댑터 평가. 결과: results/qwen25-lora-<종류>-v1
# 환경변수: HIGH_RISK_CODES="1-나 3" (검수자가 정한 고위험 코드, 비우면 지표에서 제외)
#           ADGUARD_RUN_NAME (기본 adguard-judge-v1)
# 가이드의 같은 명령을 한곳에 모은 것이다. 길이 한도는 4,096토큰(train_judge.py·eval_judge.py).
set -euo pipefail
cd "$(dirname "$0")"

VENV=/tmp/adguard-train-venv
RUN_NAME="${ADGUARD_RUN_NAME:-adguard-judge-v1}"
export HF_HOME="$PWD/.hf-cache"
export ADGUARD_RUN_NAME="$RUN_NAME"

activate() {
  [ -f "$VENV/bin/activate" ] || { echo "가상환경이 없습니다. 먼저: bash run.sh setup" >&2; exit 1; }
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
}

base_dir() {
  [ -s models/qwen25-7b.revision ] || { echo "기본 모델이 없습니다. 먼저: bash run.sh model" >&2; exit 1; }
  export ADGUARD_BASE_DIR="$PWD/models/qwen25-7b/$(cat models/qwen25-7b.revision)"
  [ -d "$ADGUARD_BASE_DIR" ] || { echo "모델 폴더가 없습니다: $ADGUARD_BASE_DIR" >&2; exit 1; }
}

kind_file() {  # oracle|retrieved → 평가 파일
  case "${1:-}" in
    oracle|retrieved) echo "eval-$1.jsonl" ;;
    *) echo "평가 종류는 oracle 또는 retrieved입니다." >&2; exit 2 ;;
  esac
}

high_risk() {
  if [ -n "${HIGH_RISK_CODES:-}" ]; then echo "--high-risk-codes $HIGH_RISK_CODES"; fi
}

cmd="${1:-}"; shift || true
case "$cmd" in
  setup)
    mkdir -p models checkpoints artifacts results logs
    nvidia-smi
    df -h /workspace
    python --version
    python -m venv --system-site-packages "$VENV"
    activate
    python -m pip install 'trl==0.26.2' 'transformers==4.57.3' 'peft==0.18.1'
    python -m pip check
    python -c 'from peft import LoraConfig; from trl import SFTConfig, SFTTrainer'
    python - <<'PY'
import torch
assert torch.cuda.is_available() and torch.cuda.is_bf16_supported(), "CUDA/BF16을 쓸 수 없습니다"
name = torch.cuda.get_device_name(0)
total_gib = torch.cuda.get_device_properties(0).total_memory / 1024**3
print(torch.__version__, torch.version.cuda, name, f"{total_gib:.1f}GiB", torch.cuda.get_arch_list())
if total_gib < 40:
    print(f"주의: VRAM {total_gib:.0f}GiB. Baseline은 가능하지만 4,096토큰 학습은 부족할 수 있습니다. "
          "먼저 'bash run.sh smoke'로 확인하고, 메모리가 모자라면 48GB GPU나 QLoRA를 별도로 기록해 실험하세요.")
PY
    python -m pip freeze --local > requirements-train.lock
    nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv > gpu.csv
    python -c 'import sys, torch; print(sys.version); print(torch.__version__, torch.version.cuda)' > runtime.txt
    echo "콘솔의 이미지 태그를 runtime.txt에 적어 두세요: printf '%s\n' '<태그>' >> runtime.txt"
    ;;
  model)
    activate
    if [ -s models/qwen25-7b.revision ]; then
      REVISION=$(cat models/qwen25-7b.revision)
    else
      REVISION=$(python -c 'from huggingface_hub import HfApi; print(HfApi().model_info("Qwen/Qwen2.5-7B-Instruct").sha)')
    fi
    [[ "$REVISION" =~ ^[0-9a-f]{40}$ ]] || { echo "모델 커밋을 확인하지 못했습니다: $REVISION" >&2; exit 1; }
    hf download Qwen/Qwen2.5-7B-Instruct --revision "$REVISION" --local-dir "models/qwen25-7b/$REVISION"
    printf '%s\n' "$REVISION" > models/qwen25-7b.revision
    ;;
  baseline)
    file=$(kind_file "${1:-}")
    activate; base_dir
    # shellcheck disable=SC2046
    python eval_judge.py --dataset "$file" $(high_risk) --out "results/qwen25-base-$1-v1"
    cat "results/qwen25-base-$1-v1/metrics.json"
    ;;
  smoke)
    activate; base_dir
    ADGUARD_SMOKE_STEPS=2 python -u train_judge.py 2>&1 | tee "logs/$RUN_NAME-smoke.log"
    ls -lh "artifacts/$RUN_NAME-smoke/"adapter_{config.json,model.safetensors}
    ;;
  train)
    activate; base_dir
    sha256sum train.jsonl validation.jsonl codes.py > "logs/$RUN_NAME-inputs.sha256"
    python -u train_judge.py 2>&1 | tee "logs/$RUN_NAME-train.log"
    ls -lh "artifacts/$RUN_NAME/"adapter_{config.json,model.safetensors}
    ;;
  eval-adapter)
    file=$(kind_file "${1:-}")
    activate; base_dir
    # shellcheck disable=SC2046
    python eval_judge.py --dataset "$file" $(high_risk) --adapter "artifacts/$RUN_NAME" --out "results/qwen25-lora-$1-v1"
    cat "results/qwen25-lora-$1-v1/metrics.json"
    ;;
  *)
    sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
