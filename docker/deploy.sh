#!/usr/bin/env bash
# EC2에서 백엔드·Agent·워커를 새 커밋으로 바꾼다. GitHub Actions가 SSM 문서(docker/aws/ssm-deploy-document.yaml)로 부른다.
# 사용: docker/deploy.sh <커밋 SHA 40자> <alembic 실행 완료 여부 true|false>
# 이 파일을 고치면 그다음 배포부터 적용된다(지금 배포는 서버에 있던 판으로 실행된다).
set -euo pipefail

target="${1:-}"
alembic_done="${2:-false}"
compose=(docker compose -f docker/compose.yaml -f docker/compose.aws.yaml)

fail() { echo "배포 중단: $*" >&2; exit 1; }

[[ "$target" =~ ^[0-9a-f]{40}$ ]] || fail "커밋 SHA 형식이 아닙니다: $target"
cd "$(dirname "$0")/.."

[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || fail "서버 저장소가 main 브랜치가 아닙니다."
# 서버 저장소는 --depth 1로 받아 두었으므로 처음 한 번은 전체 이력을 받아야 이전 판 비교가 된다
if [ "$(git rev-parse --is-shallow-repository)" = true ]; then
  git fetch --quiet --unshallow origin main
else
  git fetch --quiet origin main
fi
git cat-file -e "$target^{commit}" 2>/dev/null || fail "커밋 $target 을 찾을 수 없습니다."

current="$(git rev-parse HEAD)"
git merge-base --is-ancestor "$current" "$target" \
  || fail "서버 코드($current)가 배포할 커밋의 이전 판이 아닙니다. 서버에서 직접 확인하세요."

# 표 구조 변경이 들어 있으면 alembic을 먼저 돌려야 한다. 돌린 뒤 수동 실행에서 'alembic 실행 완료'를 체크한다.
if [ "$alembic_done" != true ] && ! git diff --quiet "$current" "$target" -- src/backend/migrations/versions; then
  git diff --name-only "$current" "$target" -- src/backend/migrations/versions >&2
  fail "마이그레이션 파일이 바뀌었습니다. alembic upgrade를 먼저 실행한 뒤 Actions에서 수동 배포하세요."
fi

git merge --ff-only --quiet "$target"
echo "코드: ${current:0:7} → ${target:0:7}"

# --wait: 상태 검사(healthcheck)가 통과할 때까지 기다린다. 실패하면 배포 실패로 끝난다.
"${compose[@]}" up -d --build --remove-orphans --wait --wait-timeout 300
"${compose[@]}" ps
docker image prune -f >/dev/null # 디스크가 차지 않게 이름 없는 옛 이미지를 지운다
echo "배포 완료: ${target:0:7}"
