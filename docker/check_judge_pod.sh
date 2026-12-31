#!/usr/bin/env bash
# 판정 모델 파드(RunPod)가 켜져 있고, .env의 모델 이름을 실제로 제공하는지 확인한다.
# 심의 테스트, 측정, 시연 전에 EC2에서 실행한다. 키 값은 화면에 찍지 않는다.
#   cd /opt/cosafy/deploy && bash docker/check_judge_pod.sh
# 다른 .env를 볼 때: bash docker/check_judge_pod.sh /경로/.env
set -u

ENV_FILE="${1:-.env}"
if [ ! -f "$ENV_FILE" ]; then
  echo "❌ $ENV_FILE 파일이 없습니다. /opt/cosafy/deploy 에서 실행하세요."
  exit 1
fi

# .env에서 마지막 값을 읽는다 (같은 이름이 두 줄이면 마지막 값이 적용되므로)
env_value() {
  grep -E "^$1=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"
}

BASE_URL="$(env_value AGENT_MODEL_BASE_URL)"
BASE_URL="${BASE_URL%/}"
MODEL="$(env_value AGENT_MODEL_NAME)"
SUGGEST_MODEL="$(env_value AGENT_SUGGEST_MODEL_NAME)"
# 챗봇 추천(AGENT_CHATBOT_ADAPTER=on)이면 추천 문구는 OpenAI가 만들어 AGENT_SUGGEST_MODEL_NAME을 쓰지 않는다
if [ "$(env_value AGENT_CHATBOT_ADAPTER)" = "on" ]; then
  SUGGEST_MODEL=""
  SUGGEST_NOTE="추천 문구는 OpenAI 사용 (AGENT_CHATBOT_ADAPTER=on), 추천 모델 이름은 확인하지 않음"
fi
API_KEY="$(env_value AGENT_MODEL_API_KEY)"

if [ -z "$BASE_URL" ] || [ -z "$MODEL" ]; then
  echo "❌ .env에 AGENT_MODEL_BASE_URL 또는 AGENT_MODEL_NAME이 비어 있습니다."
  exit 1
fi

SERVER_URL="${BASE_URL%/v1}"
echo "파드 주소: $SERVER_URL"
echo "판정 모델 이름(.env): $MODEL"
[ -n "$SUGGEST_MODEL" ] && echo "추천 문구 모델 이름(.env): $SUGGEST_MODEL"
[ -n "${SUGGEST_NOTE:-}" ] && echo "$SUGGEST_NOTE"
echo

FAILED=0

# 키가 있으면 모든 요청에 붙인다. 파드에 따라 /health도 키를 요구한다 (12/29 새 파드는 키 없이 401)
AUTH=()
[ -n "$API_KEY" ] && AUTH=(-H "Authorization: Bearer $API_KEY")

# 1) 모델 서버가 켜졌는지
HEALTH="$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 ${AUTH[@]+"${AUTH[@]}"} "$SERVER_URL/health")"
if [ "$HEALTH" = "200" ]; then
  echo "✅ 1. 모델 서버 켜짐 (/health 200)"
elif [ "$HEALTH" = "401" ] || [ "$HEALTH" = "403" ]; then
  echo "❌ 1. 모델 서버는 켜졌지만 키가 맞지 않음 (/health $HEALTH)"
  echo "   .env의 AGENT_MODEL_API_KEY가 파드의 키와 같은지 RunPod 담당에게 확인하세요."
  exit 1
else
  echo "❌ 1. 모델 서버 응답 없음 (/health $HEALTH)"
  echo "   502면 파드는 켜졌지만 모델 서버가 아직 안 떴거나 꺼진 상태입니다. RunPod 담당에게 알려 주세요."
  exit 1
fi

# 2) .env의 모델 이름을 서버가 제공하는지
MODELS_JSON="$(curl -s --max-time 15 ${AUTH[@]+"${AUTH[@]}"} "$BASE_URL/models")"
SERVED="$(printf '%s' "$MODELS_JSON" | python3 -c 'import json,sys
try:
    print("\n".join(m["id"] for m in json.load(sys.stdin).get("data", [])))
except Exception:
    pass')"

if [ -z "$SERVED" ]; then
  echo "❌ 2. 모델 목록을 못 받았습니다 (/v1/models). 키(AGENT_MODEL_API_KEY)나 주소를 확인하세요."
  exit 1
fi
echo "   서버가 제공하는 모델: $(printf '%s' "$SERVED" | tr '\n' ' ')"

for NAME in "$MODEL" ${SUGGEST_MODEL:+"$SUGGEST_MODEL"}; do
  if printf '%s\n' "$SERVED" | grep -Fxq "$NAME"; then
    echo "✅ 2. 모델 이름 일치: $NAME"
  else
    echo "❌ 2. 모델 이름 불일치: .env는 $NAME, 서버 목록에 없음"
    echo "   .env의 이름을 위 목록 중 하나로 바꾸고 워커를 다시 시작하세요."
    FAILED=1
  fi
done

echo
if [ "$FAILED" = "0" ]; then
  echo "준비 완료: 심의를 시작해도 됩니다."
else
  exit 1
fi
