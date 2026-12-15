#!/usr/bin/env bash
# RunPod 팀 공통 판정 모델 서빙 (Qwen2.5-7B Base, alias qwen25-base + 판정 LoRA 어댑터). Pod 안에서 실행한다.
#
# run.sh와 run_cp08.sh는 바꾸지 않는다. 같은 모델·같은 vLLM 설정(max-model-len 8192, alias)으로 띄우되,
#   - 외부 접속(0.0.0.0, RunPod HTTPS 프록시)을 기본으로 하고 API 키가 없으면 띄우지 않는다
#   - 키는 RunPod Secret으로 주입한 Pod 환경 변수 VLLM_API_KEY가 기본이다(재시작 후에도 같은 키). 키 파일은 대체 수단이다
#   - 가상환경이 사라져도 같은 버전으로 다시 만든다 (모델은 내려받지 않는다)
#   - 이미 서버가 떠 있으면 건드리지 않는다
#
# 사용: bash team_serving.sh <명령>
#   check               환경 점검 (읽기 전용). 버전·경로·키 유무·GPU·포트
#   status              서버 상태 (health, 인증, 모델 alias·revision, 프록시 주소). 서버가 없으면 종료 코드 1
#   save-key [--force]  (대체 수단. 기본은 RunPod Secret) 현재 셸의 VLLM_API_KEY를 /workspace의 키 파일(평문, 권한 600)에 저장
#   bootstrap           vLLM 가상환경이 없을 때만 만든다 (있으면 아무것도 하지 않는다). 새로 만드는 경로는 실제 Pod에서 검증 전
#   start               서버 시작. 이미 떠 있으면 아무것도 하지 않는다
#   stop [--yes]        이 스크립트가 띄운 서버를 내린다. 다른 방법으로 띄운 서버는 --yes가 있어야 내린다
#   restart             stop 후 start
#   boot                Pod 시작 때 쓰는 명령: bootstrap(필요할 때만) 후 start. 여러 번 실행해도 안전하다 (자동 시작 연결은 미검증)
#   proxy-url           Agent .env에 넣을 AGENT_MODEL_BASE_URL
#   lock                현재 가상환경의 pip freeze를 키 파일 폴더에 저장 (이미 있으면 건드리지 않는다)
# 환경 변수: TEAM_SERVING_DIR (기본 /workspace/team-serving), VLLM_VENV (기본 /root/.vllm-venv-cp08),
#           VLLM_HOST (기본 0.0.0.0), VLLM_API_KEY, BASE_MODEL_DIR (기본 보관된 Base 모델 폴더),
#           ADAPTER_NAME (기본 adguard-judge-v2), ADAPTER_DIR (기본 $TEAM_SERVING_DIR/adapters/<ADAPTER_NAME>),
#           TEAM_SERVING_ADAPTER (on 기본 | off). 어댑터 폴더가 있으면 Base와 함께 올려 두 이름(qwen25-base, 어댑터 이름)을 함께 제공한다.
#           어댑터 폴더에 SHA256SUMS가 있으면 start 전에 검사하고, 맞지 않으면 띄우지 않는다. 바꾼 뒤에는 restart가 필요하다
set -euo pipefail

ROOT="${TEAM_SERVING_DIR:-/workspace/team-serving}"
VENV="${VLLM_VENV:-/root/.vllm-venv-cp08}"
REVISION="a09a35458c702b33eeacc393d103063234e8bc28"
BASE_DIR="${BASE_MODEL_DIR:-/workspace/runpod-upload-v8_1_candidate_guard_graph/models/qwen25-7b/$REVISION}"
ALIAS="qwen25-base"
PORT=8000
HOST="${VLLM_HOST:-0.0.0.0}"
VLLM_VERSION="0.11.0"
TRANSFORMERS_VERSION="4.57.3"
TORCH_PREFIX="2.8.0"
ADAPTER_NAME="${ADAPTER_NAME:-adguard-judge-v2}"
ADAPTER_DIR="${ADAPTER_DIR:-$ROOT/adapters/$ADAPTER_NAME}"
ADAPTER_SWITCH="${TEAM_SERVING_ADAPTER:-on}"
KEY_FILE="$ROOT/serving.env"
PID_FILE="$ROOT/vllm.pid"
LOG_DIR="$ROOT/logs"
LOG_FILE="$LOG_DIR/vllm-serve.log"

say() { printf '%s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit "${2:-1}"; }

pod_id() {
  if [ -n "${RUNPOD_POD_ID:-}" ]; then printf '%s' "$RUNPOD_POD_ID"; return; fi
  # ssh로 들어온 셸에는 Pod 환경 변수가 없을 수 있어 PID 1의 환경에서 이 값 하나만 읽는다
  [ -r /proc/1/environ ] && tr '\0' '\n' < /proc/1/environ | sed -n 's/^RUNPOD_POD_ID=//p' | head -n 1 || true
}

proxy_url() {
  local id; id="$(pod_id)"
  printf 'https://%s-%s.proxy.runpod.net/v1' "${id:-<pod-id>}" "$PORT"
}

KEY_ORIGIN="없음"
load_key() {
  # Pod 환경 변수(RunPod Secret)가 우선, 없을 때만 키 파일(대체). 값은 출력하지 않는다
  if [ -n "${VLLM_API_KEY:-}" ]; then
    KEY_ORIGIN="환경 변수 VLLM_API_KEY (RunPod Secret 또는 셸)"
  elif [ -r "$KEY_FILE" ]; then
    # shellcheck disable=SC1090
    . "$KEY_FILE"
    KEY_ORIGIN="키 파일($KEY_FILE, 대체 수단)"
  fi
  export VLLM_API_KEY="${VLLM_API_KEY:-}"
}

key_source() { printf '%s' "$KEY_ORIGIN"; }

healthy() {
  python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/health', timeout=3)" 2>/dev/null
}

venv_ok() {
  [ -x "$VENV/bin/vllm" ] && "$VENV/bin/python" - "$VLLM_VERSION" "$TRANSFORMERS_VERSION" "$TORCH_PREFIX" <<'PY' 2>/dev/null
import sys, importlib.metadata as md
vllm, tf, torch_prefix = sys.argv[1:4]
ok = md.version("vllm") == vllm and md.version("transformers") == tf and md.version("torch").startswith(torch_prefix)
raise SystemExit(0 if ok else 1)
PY
}

model_ok() {
  [ -d "$BASE_DIR" ] && [ -s "$BASE_DIR/config.json" ] || return 1
  case "$BASE_DIR" in */"$REVISION") return 0 ;; *) return 1 ;; esac
}

adapter_wanted() {  # 어댑터를 올릴지: 켜져 있고 폴더가 있을 때만
  [ "$ADAPTER_SWITCH" != off ] && [ -d "$ADAPTER_DIR" ]
}

adapter_ok() {  # 어댑터 파일·기본 모델·해시 확인. 실패 이유를 출력하고 1을 돌려준다
  [ -s "$ADAPTER_DIR/adapter_config.json" ] && [ -s "$ADAPTER_DIR/adapter_model.safetensors" ] \
    || { say "어댑터 파일이 없습니다: $ADAPTER_DIR (adapter_config.json, adapter_model.safetensors)"; return 1; }
  # 같은 Base(Qwen2.5-7B, qwen25-7b 폴더)로 학습한 어댑터만 올린다
  grep -q "qwen25-7b" "$ADAPTER_DIR/adapter_config.json" \
    || { say "어댑터의 기본 모델이 qwen25-7b가 아닙니다: $ADAPTER_DIR/adapter_config.json"; return 1; }
  if [ -s "$ADAPTER_DIR/SHA256SUMS" ]; then
    ( cd "$ADAPTER_DIR" && sha256sum --quiet -c SHA256SUMS ) || { say "어댑터 해시가 SHA256SUMS와 다릅니다: $ADAPTER_DIR"; return 1; }
  fi
}

pid_alive() {
  [ -s "$PID_FILE" ] || return 1
  local pid; pid="$(cat "$PID_FILE")"
  kill -0 "$pid" 2>/dev/null && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q "vllm serve"
}

find_server_pids() {  # 다른 방법으로 띄운 qwen25-base 서버의 PID (이 PID 자체가 아닌 vllm serve 프로세스만)
  pgrep -f "vllm serve .*--served-model-name $ALIAS" || true
}

cmd_check() {
  load_key
  say "== 팀 공통 서빙 점검 (읽기 전용) =="
  say "Pod ID: $(pod_id)"
  say "프록시 주소: $(proxy_url)"
  say "Python: $(python3 --version 2>&1)"
  if [ -x "$VENV/bin/python" ]; then
    "$VENV/bin/python" - <<'PY' 2>&1 || true
import importlib.metadata as md
print("가상환경 패키지: vllm", md.version("vllm"), "| transformers", md.version("transformers"), "| torch", md.version("torch"))
PY
  else
    say "가상환경: 없음 ($VENV) -> bootstrap 필요"
  fi
  if venv_ok; then say "가상환경 버전 검사: 통과 (vllm $VLLM_VERSION, transformers $TRANSFORMERS_VERSION, torch $TORCH_PREFIX.x)"; else say "가상환경 버전 검사: 실패 또는 없음"; fi
  if model_ok; then say "모델 폴더: 있음, revision $REVISION"; else say "모델 폴더: 없음 또는 revision 불일치 ($BASE_DIR). 다시 내려받지 않습니다"; fi
  if [ "$ADAPTER_SWITCH" = off ]; then
    say "어댑터: 끔 (TEAM_SERVING_ADAPTER=off). Base만 올립니다"
  elif ! [ -d "$ADAPTER_DIR" ]; then
    say "어댑터: 폴더 없음 ($ADAPTER_DIR). Base만 올립니다"
  elif adapter_ok; then
    say "어댑터: $ADAPTER_NAME 있음 ($ADAPTER_DIR), sha256 $(sha256sum "$ADAPTER_DIR/adapter_model.safetensors" | cut -c1-16)…$( [ -s "$ADAPTER_DIR/SHA256SUMS" ] && printf ', SHA256SUMS 일치' || printf ', SHA256SUMS 없음')"
  fi
  say "API 키 출처: $(key_source) (값은 출력하지 않음)"
  say "서버 호스트 설정: $HOST, 포트 $PORT"
  if healthy; then say "서버 health: 응답함"; else say "서버 health: 응답 없음"; fi
  if pid_alive; then say "이 스크립트의 PID 파일: 살아 있음 ($(cat "$PID_FILE"))"; else say "이 스크립트의 PID 파일: 없음 (서버가 다른 방법으로 떠 있을 수 있음: $(find_server_pids | tr '\n' ' '))"; fi
  nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader 2>/dev/null || say "GPU: 확인 못 함"
  df -h /workspace /root 2>/dev/null | tail -n 2
}

cmd_status() {
  load_key
  if ! healthy; then say "서버: 응답 없음 (127.0.0.1:$PORT/health)"; exit 1; fi
  say "서버 health: 정상"
  PORT="$PORT" ALIAS="$ALIAS" REVISION="$REVISION" ADAPTER_NAME="$ADAPTER_NAME" python3 - <<'PY'
import json, os, urllib.error, urllib.request
port, alias, revision = os.environ["PORT"], os.environ["ALIAS"], os.environ["REVISION"]
adapter = os.environ["ADAPTER_NAME"]
key = os.environ.get("VLLM_API_KEY", "")
url = f"http://127.0.0.1:{port}/v1/models"
try:
    urllib.request.urlopen(url, timeout=5)
    print("인증: 키 없는 요청이 통과했습니다 (키가 걸려 있지 않음)")
except urllib.error.HTTPError as exc:
    print(f"인증: 키 없는 요청은 HTTP {exc.code}로 거절됨")
if not key:
    print("키가 없어 모델 목록을 확인하지 못했습니다 (VLLM_API_KEY 또는 키 파일)")
    raise SystemExit(0)
try:
    data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"}), timeout=5))["data"]
except urllib.error.HTTPError as exc:
    raise SystemExit(f"키를 붙인 요청이 HTTP {exc.code}로 거절됨: 서버의 키와 이 셸의 키가 다릅니다")
for model in data:
    root = model.get("root") or ""
    if model.get("parent"):  # LoRA 어댑터: 같은 서버의 Base 위에 얹힌 이름
        print(f"어댑터: name={model['id']} parent={model['parent']} path={root}")
        if model["id"] != adapter or model["parent"] != alias:
            print(f"  경고: 어댑터는 {adapter}(parent {alias})여야 합니다")
        continue
    print(f"모델: alias={model['id']} max_model_len={model.get('max_model_len')} revision={root.rstrip('/').rsplit('/', 1)[-1]}")
    if model["id"] != alias:
        print(f"  경고: alias가 {alias}가 아닙니다")
    if not root.endswith(revision):
        print(f"  경고: revision이 {revision}가 아닙니다")
PY
  say "프록시 주소: $(proxy_url)"
  if adapter_wanted; then
    say "Agent .env: AGENT_MODEL_BASE_URL=$(proxy_url) / AGENT_MODEL_NAME=$ADAPTER_NAME / AGENT_SUGGEST_MODEL_NAME=$ALIAS / AGENT_MODEL_API_KEY=<서버 키와 같은 값>"
  else
    say "Agent .env: AGENT_MODEL_BASE_URL=$(proxy_url) / AGENT_MODEL_NAME=$ALIAS / AGENT_MODEL_API_KEY=<서버 키와 같은 값>"
  fi
}

cmd_save_key() {
  local force=0; [ "${1:-}" = "--force" ] && force=1
  mkdir -p "$ROOT"
  if [ -e "$KEY_FILE" ] && [ "$force" -ne 1 ]; then die "키 파일이 이미 있습니다: $KEY_FILE (바꾸려면 --force)"; fi
  local key="${VLLM_API_KEY:-}"
  if [ -z "$key" ]; then
    [ -t 0 ] || die "VLLM_API_KEY가 현재 셸에 없습니다. 서버를 띄울 때 쓴 셸에서 실행하거나 터미널에서 직접 입력하세요"
    printf '기존 VLLM_API_KEY를 입력하세요(화면에 표시되지 않음): ' >&2
    read -rs key; echo >&2
  fi
  [ -n "$key" ] || die "빈 키는 저장하지 않습니다"
  ( umask 077; printf 'export VLLM_API_KEY=%q\n' "$key" > "$KEY_FILE" )
  chmod 600 "$KEY_FILE"
  say "키 파일을 저장했습니다: $KEY_FILE (권한 600, 값은 출력하지 않음). 이 파일은 git에 올리지 않습니다"
}

cmd_bootstrap() {
  if venv_ok; then say "가상환경이 이미 정상입니다: $VENV (아무것도 바꾸지 않음)"; return 0; fi
  if [ -e "$VENV" ]; then
    die "가상환경이 있지만 버전 검사에 실패했습니다: $VENV. 지우지 않습니다. 다른 위치에 만들려면 VLLM_VENV=/root/.vllm-venv-new bash $0 bootstrap"
  fi
  local torch_version
  torch_version="$(python3 -c 'import torch; print(torch.__version__)' 2>/dev/null)" || die "시스템 torch를 찾지 못했습니다. 이 이미지는 torch $TORCH_PREFIX가 들어 있어야 합니다"
  case "$torch_version" in "$TORCH_PREFIX"*) ;; *) die "시스템 torch가 $torch_version 입니다. vLLM $VLLM_VERSION은 $TORCH_PREFIX.x가 필요합니다" ;; esac
  mkdir -p "$ROOT" /root/.pip-tmp
  local constraints="$ROOT/constraints.txt"
  printf 'torch==%s\ntransformers==%s\n' "$torch_version" "$TRANSFORMERS_VERSION" > "$constraints"
  say "가상환경을 만듭니다: $VENV (컨테이너 디스크. /workspace의 FUSE에서는 venv 생성이 실패합니다)"
  python3 -m venv --system-site-packages "$VENV"
  TMPDIR=/root/.pip-tmp PIP_CACHE_DIR="${PIP_CACHE_DIR:-$ROOT/pip-cache}" \
    "$VENV/bin/python" -m pip install -c "$constraints" "vllm==$VLLM_VERSION"
  venv_ok || die "설치 후 버전 검사에 실패했습니다. 로그를 확인하세요"
  say "가상환경 준비 완료: $("$VENV/bin/vllm" --version 2>/dev/null | tail -n 1)"
  cmd_lock
}

cmd_lock() {
  local lock="$ROOT/requirements-vllm-team.lock"
  mkdir -p "$ROOT"
  if [ -e "$lock" ]; then say "lock 파일이 이미 있습니다: $lock (건드리지 않음)"; return 0; fi
  venv_ok || die "가상환경이 정상이 아니라 lock을 만들지 않습니다"
  "$VENV/bin/python" -m pip freeze --local > "$lock"
  say "lock 저장: $lock ($(wc -l < "$lock")줄)"
}

cmd_start() {
  load_key
  if [ "$HOST" != 127.0.0.1 ] && [ -z "${VLLM_API_KEY:-}" ]; then
    die "외부 접속(VLLM_HOST=$HOST)에는 VLLM_API_KEY가 필요합니다. 기본: RunPod Secret을 Pod 환경 변수 VLLM_API_KEY로 주입. 대체: bash $0 save-key" 2
  fi
  if healthy; then
    say "서버가 이미 떠 있습니다 (127.0.0.1:$PORT). 아무것도 바꾸지 않았습니다. 현재 설정 확인: bash $0 status"
    say "참고: 이미 뜬 서버가 127.0.0.1에만 열려 있으면 프록시로 접속할 수 없습니다. 바꾸려면 서버를 내리고 다시 띄워야 합니다."
    return 0
  fi
  model_ok || die "모델 폴더가 없거나 revision이 맞지 않습니다: $BASE_DIR. 다시 내려받지 않으므로 /workspace의 보관본을 확인하세요"
  venv_ok || die "vLLM 가상환경이 없거나 버전이 다릅니다. 먼저: bash $0 bootstrap"
  local lora=()
  if adapter_wanted; then
    adapter_ok || die "어댑터를 올리지 않습니다. 고치거나 Base만 띄우려면: TEAM_SERVING_ADAPTER=off bash $0 start"
    lora=(--enable-lora --max-lora-rank 16 --lora-modules "$ADAPTER_NAME=$ADAPTER_DIR")
    say "어댑터를 함께 올립니다: $ADAPTER_NAME ($ADAPTER_DIR)"
  else
    say "어댑터 없이 Base만 올립니다 ($( [ "$ADAPTER_SWITCH" = off ] && printf 'TEAM_SERVING_ADAPTER=off' || printf '폴더 없음: %s' "$ADAPTER_DIR"))"
  fi
  mkdir -p "$LOG_DIR"
  # 모델은 로컬에서만 읽는다 (Hugging Face 접속·재다운로드 금지). 키는 명령줄이 아니라 환경 변수로 넘긴다
  HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_API_KEY="$VLLM_API_KEY" \
    nohup setsid "$VENV/bin/vllm" serve "$BASE_DIR" --host "$HOST" --port "$PORT" \
    --max-model-len 8192 --served-model-name "$ALIAS" ${lora[@]+"${lora[@]}"} >> "$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
  say "vLLM 서버 시작 (pid $(cat "$PID_FILE"), 호스트 $HOST:$PORT). 로그: $LOG_FILE"
  local i
  for i in $(seq 1 120); do
    if healthy; then say "health 정상 (${i}번째 확인)"; cmd_status; return 0; fi
    pid_alive || { say "서버가 종료됐습니다. 로그 끝부분:" >&2; tail -n 40 "$LOG_FILE" >&2; exit 1; }
    sleep 5
  done
  die "10분 안에 준비되지 않았습니다. 로그: $LOG_FILE"
}

cmd_stop() {
  local yes=0; [ "${1:-}" = "--yes" ] && yes=1
  if pid_alive; then
    local pid; pid="$(cat "$PID_FILE")"
    kill "$pid"
    for _ in $(seq 1 60); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    rm -f "$PID_FILE"
    say "서버를 내렸습니다 (pid $pid)."
    return 0
  fi
  local others; others="$(find_server_pids)"
  if [ -z "$others" ]; then say "내릴 서버가 없습니다."; return 0; fi
  if [ "$yes" -ne 1 ]; then
    say "이 스크립트가 띄우지 않은 서버가 떠 있습니다 (pid: $(echo "$others" | tr '\n' ' ')). 내리려면: bash $0 stop --yes"
    say "다른 사람이 쓰고 있는지 먼저 확인하세요."
    return 1
  fi
  # shellcheck disable=SC2086
  kill $others
  sleep 5
  say "서버를 내렸습니다 (pid: $(echo "$others" | tr '\n' ' '))."
}

case "${1:-help}" in
  check) cmd_check ;;
  status) cmd_status ;;
  save-key) shift; cmd_save_key "$@" ;;
  bootstrap) cmd_bootstrap ;;
  start) cmd_start ;;
  stop) shift; cmd_stop "$@" ;;
  restart) cmd_stop; cmd_start ;;
  boot) cmd_bootstrap; cmd_start ;;
  proxy-url) proxy_url; echo ;;
  lock) cmd_lock ;;
  help|-h|--help) sed -n '2,/^set -euo pipefail/{/^#/s/^# \{0,1\}//p}' "$0" ;;
  *) sed -n '2,/^set -euo pipefail/{/^#/s/^# \{0,1\}//p}' "$0" >&2; exit 2 ;;
esac
