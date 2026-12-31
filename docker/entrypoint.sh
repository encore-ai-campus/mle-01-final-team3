#!/bin/sh
# 연결된 .env를 컨테이너용으로 고쳐 /app/.env에 쓴 뒤 프로그램을 실행한다. 원본 .env는 바꾸지 않는다.
set -eu
src=/run/app.env
dst=/app/.env
if [ ! -f "$src" ]; then
  echo ".env가 없습니다. 저장소 최상위에 .env를 먼저 만드세요." >&2
  exit 1
fi
umask 077

# 컨테이너 안의 localhost는 컨테이너 자신이라, 내 컴퓨터의 DB 터널 주소로 바꾼다 (DB_HOST가 있을 때만)
if [ -n "${DB_HOST:-}" ]; then
  sed -E "s#^((AGENT_)?DATABASE_URL=.*@)(localhost|127\.0\.0\.1)([:/])#\1${DB_HOST}\4#" "$src" > "$dst"
else
  cat "$src" > "$dst"
fi

# 워커는 환경변수를 .env보다 우선한다. .env만 읽는 경우에도 같은 값이 보이게, compose가 정한 값을 .env 맨 뒤에 덧붙인다
echo >> "$dst"
for name in AGENT_URL PUBLIC_BASE_URL AGENT_BACKEND_BASE_URL LAW_AUTO_LOAD DENSE_VECTOR_BACKEND; do
  value=$(printenv "$name" || true)
  if [ -n "$value" ]; then
    echo "$name=$value" >> "$dst"
  fi
done
exec "$@"
