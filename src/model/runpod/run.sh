#!/usr/bin/env bash
# RunPod Pod에서 판정 모델 Baseline 측정과 LoRA 학습을 실행한다 (파인튜닝 가이드 10.3~10.5절).
#
# 올릴 파일(같은 폴더): prepare_upload가 모은 파일 전부. run.sh train_judge.py eval_judge.py eval_judge_vllm.py
#   codes.py prediction_schema.json source-commit.txt eval-oracle.jsonl eval-retrieved.jsonl (학습 시 train.jsonl validation.jsonl도)
# 사용:   bash run.sh <명령> [인자]
#   setup                  환경·패키지 고정, GPU 확인 (처음 한 번. Pod를 다시 만들면 다시)
#   model                  기본 모델(ADGUARD_BASE_MODEL, 기본 Qwen2.5-7B-Instruct) 커밋 고정 후 내려받기
#   baseline oracle|retrieved     기본 모델 평가. 결과: results/<모델>-base-<종류>-v1 (Qwen2.5-7B는 <모델>=qwen25)
#   smoke                  2스텝 학습으로 학습 경로·저장 확인
#   train                  LoRA 본 학습
#   eval-adapter oracle|retrieved 학습한 어댑터 평가. 결과: results/<모델>-lora-<종류>-v1
# 운영과 같은 조건(vLLM + JSON 스키마 제약 + 운영 응답 검사)의 평가:
#   serve [base|adapter]   vLLM 서버를 백그라운드로 띄운다. adapter면 LoRA도 함께 올린다. 로그: logs/vllm-serve.log
#   eval-vllm oracle|retrieved [base|adapter]  결과: results/<모델>-<base|lora>-<종류>-<VLLM_EVAL_TAG>
#   stop-serve             vLLM 서버를 내린다 (학습·eval_judge.py 전에 GPU를 비운다)
# 환경변수: HIGH_RISK_CODES="1-나 3" (검수자가 정한 고위험 코드, 비우면 지표에서 제외)
#           ADGUARD_RUN_NAME (기본 adguard-judge-v1), VLLM_VERSION (기본 0.11.0), VLLM_VENV (기본 ./.vllm-venv)
#           VLLM_EVAL_TAG (기본 vllm-v3: 판정·코드·근거 조합까지 좁힌 스키마. v2는 후보 ID·코드만, v1은 좁히기 전)
#           VLLM_EVAL_VARIANT (실험용, 기본 production. evidence-first | evidence-first-hint. 결과 폴더 끝에 붙는다)
#           VLLM_EVAL_MAX_LAWS (실험용, 기본 0=전부. 프롬프트 법령 근거를 앞에서부터 N개만 남김. 결과 폴더 끝에 -topN)
#           ADGUARD_BASE_MODEL (기본 Qwen/Qwen2.5-7B-Instruct. Qwen/Qwen3-8B도 등록됨). 모델 폴더·서버 이름·결과 이름이 모델별로 나뉜다:
#             Qwen2.5-7B → models/qwen25-7b, 서버 이름 qwen25-base, 결과 qwen25-*
#             Qwen3-8B   → models/qwen3-8b, 서버 이름 qwen3-8b-base, 결과 qwen3-8b-* (평가 요청에서 생각 모드를 끔)
#           VLLM_HOST (기본 127.0.0.1 = Pod 안에서만 접속). Agent가 밖에서 부르게 하려면 0.0.0.0 (VLLM_API_KEY 필수)
#           VLLM_API_KEY (vLLM이 요구할 키. serve와 eval-vllm이 같은 값을 쓴다. Agent의 AGENT_MODEL_API_KEY에 같은 값)
# 가이드의 같은 명령을 한곳에 모은 것이다. 길이 한도는 4,096토큰(train_judge.py·eval_judge.py).
set -euo pipefail
cd "$(dirname "$0")"

VENV=/tmp/adguard-train-venv
VLLM_VENV="${VLLM_VENV:-$PWD/.vllm-venv}"
VLLM_VERSION="${VLLM_VERSION:-0.11.0}"
VLLM_PORT=8000
VLLM_HOST="${VLLM_HOST:-127.0.0.1}"
VLLM_EVAL_TAG="${VLLM_EVAL_TAG:-vllm-v3}"
VLLM_EVAL_VARIANT="${VLLM_EVAL_VARIANT:-production}"
VLLM_EVAL_MAX_LAWS="${VLLM_EVAL_MAX_LAWS:-0}"
RUN_NAME="${ADGUARD_RUN_NAME:-adguard-judge-v1}"
BASE_MODEL="${ADGUARD_BASE_MODEL:-Qwen/Qwen2.5-7B-Instruct}"
# 기본 모델별 이름. 기존 Qwen2.5-7B 이름(qwen25-7b, qwen25-base, qwen25-*)은 그대로 둔다
case "$BASE_MODEL" in
  Qwen/Qwen2.5-7B-Instruct) BASE_KEY=qwen25-7b; BASE_TAG=qwen25; CHAT_KWARGS="" ;;
  # Qwen3은 기본으로 생각 과정(<think>)을 먼저 쓴다. 운영 조건(JSON 스키마 제약, 512토큰)에 맞게 평가 요청에서 끈다
  Qwen/Qwen3-8B) BASE_KEY=qwen3-8b; BASE_TAG=qwen3-8b; CHAT_KWARGS='{"enable_thinking": false}' ;;
  *) echo "run.sh에 등록되지 않은 기본 모델입니다: $BASE_MODEL (run.sh의 ADGUARD_BASE_MODEL 목록에 추가하세요)" >&2; exit 2 ;;
esac
SERVED_BASE="$BASE_TAG-base"
export HF_HOME="$PWD/.hf-cache"
export ADGUARD_RUN_NAME="$RUN_NAME"

activate() {
  [ -f "$VENV/bin/activate" ] || { echo "가상환경이 없습니다. 먼저: bash run.sh setup" >&2; exit 1; }
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
}

base_dir() {
  [ -s "models/$BASE_KEY.revision" ] || { echo "기본 모델($BASE_MODEL)이 없습니다. 먼저: bash run.sh model" >&2; exit 1; }
  export ADGUARD_BASE_DIR="$PWD/models/$BASE_KEY/$(cat "models/$BASE_KEY.revision")"
  [ -d "$ADGUARD_BASE_DIR" ] || { echo "모델 폴더가 없습니다: $ADGUARD_BASE_DIR" >&2; exit 1; }
}

kind_file() {  # oracle|retrieved → 평가 파일
  case "${1:-}" in
    oracle|retrieved) echo "eval-$1.jsonl" ;;
    *) echo "평가 종류는 oracle 또는 retrieved입니다." >&2; exit 2 ;;
  esac
}

vllm_running() {
  [ -s logs/vllm.pid ] && kill -0 "$(cat logs/vllm.pid)" 2>/dev/null
}

vllm_healthy() {
  python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$VLLM_PORT/health', timeout=3)" 2>/dev/null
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
    if [ -s "models/$BASE_KEY.revision" ]; then
      REVISION=$(cat "models/$BASE_KEY.revision")
    else
      REVISION=$(python -c 'import sys; from huggingface_hub import HfApi; print(HfApi().model_info(sys.argv[1]).sha)' "$BASE_MODEL")
    fi
    [[ "$REVISION" =~ ^[0-9a-f]{40}$ ]] || { echo "모델 커밋을 확인하지 못했습니다: $REVISION" >&2; exit 1; }
    hf download "$BASE_MODEL" --revision "$REVISION" --local-dir "models/$BASE_KEY/$REVISION"
    printf '%s\n' "$REVISION" > "models/$BASE_KEY.revision"
    ;;
  baseline)
    file=$(kind_file "${1:-}")
    activate; base_dir
    # shellcheck disable=SC2046
    python eval_judge.py --dataset "$file" $(high_risk) --out "results/$BASE_TAG-base-$1-v1"
    cat "results/$BASE_TAG-base-$1-v1/metrics.json"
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
    python eval_judge.py --dataset "$file" $(high_risk) --adapter "artifacts/$RUN_NAME" --out "results/$BASE_TAG-lora-$1-v1"
    cat "results/$BASE_TAG-lora-$1-v1/metrics.json"
    ;;
  serve)
    mode="${1:-base}"
    base_dir
    lora=()
    case "$mode" in
      base) ;;
      adapter)
        [ -f "artifacts/$RUN_NAME/adapter_config.json" ] || { echo "어댑터가 없습니다: artifacts/$RUN_NAME" >&2; exit 1; }
        # 다른 기본 모델로 학습한 어댑터는 올리지 않는다 (adapter_config.json의 base_model_name_or_path)
        grep -q "models/$BASE_KEY/" "artifacts/$RUN_NAME/adapter_config.json" \
          || { echo "어댑터 $RUN_NAME은(는) $BASE_MODEL로 학습한 것이 아닙니다. ADGUARD_BASE_MODEL을 확인하세요." >&2; exit 1; }
        lora=(--enable-lora --max-lora-rank 16 --lora-modules "$RUN_NAME=artifacts/$RUN_NAME") ;;
      *) echo "serve 인자는 base 또는 adapter입니다." >&2; exit 2 ;;
    esac
    if vllm_running; then
      echo "vLLM 서버가 이미 떠 있습니다 (pid $(cat logs/vllm.pid)). 바꾸려면 먼저: bash run.sh stop-serve" >&2; exit 1
    fi
    # 밖에서 접속할 수 있게 열면 키 없이는 띄우지 않는다. 키는 명령줄이 아니라 환경 변수로 넘겨 ps에 보이지 않게 한다
    if [ "$VLLM_HOST" != 127.0.0.1 ] && [ -z "${VLLM_API_KEY:-}" ]; then
      echo "외부 접속(VLLM_HOST=$VLLM_HOST)에는 VLLM_API_KEY가 필요합니다. 예: export VLLM_API_KEY=\$(openssl rand -hex 24)" >&2; exit 2
    fi
    if [ ! -x "$VLLM_VENV/bin/vllm" ]; then
      # 학습 환경과 섞이지 않게 따로 설치하되, Pod 이미지의 torch를 그대로 쓰도록 고정한다.
      # torch·CUDA 라이브러리를 새로 받으면 10GB 안팎이라 기본 50GB 디스크가 찬다(Errno 28).
      # 이미지의 torch가 vLLM 요구 버전과 다르면 pip가 바로 멈춘다. 그때는 VLLM_VERSION을 그 torch에 맞는 버전으로 정한다.
      df -h "$PWD" | tail -1
      rm -rf "$VLLM_VENV" .pip-tmp
      mkdir -p .pip-tmp
      python -m venv --system-site-packages "$VLLM_VENV"
      python -c 'import torch; print("torch==" + torch.__version__)' > .pip-tmp/constraints.txt
      # vLLM 0.11.0은 transformers 상한이 없어 5.x가 깔리는데, 5.x에는 vLLM이 쓰는 토크나이저 속성
      # (all_special_tokens_extended)이 없어 서버가 뜨지 않는다. 학습 환경과 같은 4.57.3으로 고정한다
      echo "transformers==4.57.3" >> .pip-tmp/constraints.txt
      echo "고정 버전: $(tr '\n' ' ' < .pip-tmp/constraints.txt)"
      TMPDIR="$PWD/.pip-tmp" "$VLLM_VENV/bin/python" -m pip install --no-cache-dir \
        -c .pip-tmp/constraints.txt "vllm==$VLLM_VERSION"
      rm -rf .pip-tmp
      "$VLLM_VENV/bin/python" -m pip freeze --local > requirements-vllm.lock
      df -h "$PWD" | tail -1
    fi
    mkdir -p logs
    # 가이드 6절의 서빙 명령과 같은 설정. 기본 모델은 $SERVED_BASE(예: qwen25-base), 어댑터는 $RUN_NAME 이름으로 요청한다
    # VLLM_API_KEY가 있으면 vLLM이 환경 변수에서 읽어 /v1 요청마다 Bearer 키를 요구한다 (/health는 키 없이 열림)
    nohup "$VLLM_VENV/bin/vllm" serve "$ADGUARD_BASE_DIR" --host "$VLLM_HOST" --port "$VLLM_PORT" \
      --max-model-len 8192 --served-model-name "$SERVED_BASE" "${lora[@]}" > logs/vllm-serve.log 2>&1 &
    echo $! > logs/vllm.pid
    echo "vLLM 서버 시작 (pid $!). 준비될 때까지 기다립니다. 로그: logs/vllm-serve.log"
    for _ in $(seq 1 120); do
      if vllm_healthy; then
        # 제공 모델 목록. 키를 걸었으면 키 없는 요청이 막히는지도 확인한다 (키는 출력하지 않는다)
        VLLM_PORT="$VLLM_PORT" python3 - <<'PY'
import json, os, urllib.error, urllib.request
url = f"http://127.0.0.1:{os.environ['VLLM_PORT']}/v1/models"
key = os.environ.get("VLLM_API_KEY", "")
if key:
    try:
        urllib.request.urlopen(url, timeout=5)
        raise SystemExit("VLLM_API_KEY를 설정했는데 키 없는 요청이 통과했습니다. vLLM의 키 설정을 확인하세요.")
    except urllib.error.HTTPError as exc:
        print(f"인증 확인: 키 없는 요청은 HTTP {exc.code}로 거절됨")
request = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"} if key else {})
print(json.load(urllib.request.urlopen(request, timeout=5))["data"])
PY
        if [ "$VLLM_HOST" != 127.0.0.1 ]; then
          echo "Agent의 AGENT_MODEL_BASE_URL: https://${RUNPOD_POD_ID:-<pod-id>}-$VLLM_PORT.proxy.runpod.net/v1"
          echo "  RunPod Pod 설정에서 HTTP 포트 $VLLM_PORT 를 노출해야 합니다. AGENT_MODEL_NAME은 위 목록의 id, AGENT_MODEL_API_KEY는 VLLM_API_KEY와 같은 값"
        fi
        exit 0
      fi
      vllm_running || { echo "서버가 종료됐습니다. 로그 끝부분:" >&2; tail -n 40 logs/vllm-serve.log >&2; exit 1; }
      sleep 5
    done
    echo "10분 안에 준비되지 않았습니다. 로그를 확인하세요: logs/vllm-serve.log" >&2; exit 1
    ;;
  eval-vllm)
    file=$(kind_file "${1:-}")
    case "${2:-base}" in
      base) model="$SERVED_BASE"; tag="$BASE_TAG-base" ;;
      adapter) model="$RUN_NAME"; tag="$BASE_TAG-lora" ;;
      *) echo "모델은 base 또는 adapter입니다." >&2; exit 2 ;;
    esac
    vllm_healthy || { echo "vLLM 서버가 없습니다. 먼저: bash run.sh serve ${2:-base}" >&2; exit 1; }
    # 표준 라이브러리만 쓰므로 시스템 python3로 실행한다
    # shellcheck disable=SC2046
    out="results/$tag-$1-$VLLM_EVAL_TAG"
    [ "$VLLM_EVAL_VARIANT" = production ] || out="$out-$VLLM_EVAL_VARIANT"
    [ "$VLLM_EVAL_MAX_LAWS" = 0 ] || out="$out-top$VLLM_EVAL_MAX_LAWS"
    chat=()
    [ -z "$CHAT_KWARGS" ] || chat=(--chat-template-kwargs "$CHAT_KWARGS")
    python3 eval_judge_vllm.py --dataset "$file" --model "$model" $(high_risk) --variant "$VLLM_EVAL_VARIANT" \
      --max-laws "$VLLM_EVAL_MAX_LAWS" "${chat[@]}" --out "$out"
    cat "$out/metrics.json"
    ;;
  stop-serve)
    if vllm_running; then
      pid=$(cat logs/vllm.pid)
      kill "$pid"
      for _ in $(seq 1 60); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
      echo "vLLM 서버를 내렸습니다."
    else
      echo "떠 있는 vLLM 서버가 없습니다."
    fi
    rm -f logs/vllm.pid
    nvidia-smi --query-gpu=memory.used,memory.total --format=csv
    ;;
  *)
    sed -n '2,/^set -euo pipefail/{/^#/s/^# \{0,1\}//p}' "$0"
    exit 2
    ;;
esac
