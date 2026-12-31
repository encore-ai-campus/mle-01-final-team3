# AdGuard AI 백엔드

FastAPI 백엔드입니다. 로그인·권한, 검토 요청과 보고서, 법무 검토, 알림, 관리자 사용자 API를 제공합니다. 아래 명령은 별도 표시가 없으면 `src/backend` 폴더에서 실행합니다. [인증·권한 검증](../../docs/백엔드/백엔드_인증_권한_검증.md)과 [검토 흐름·Agent 연동](../../docs/백엔드/백엔드_검토흐름_Agent연동.md)에 상세 계약이 있습니다.

## 처음 설정

1. PostgreSQL 17 설치
   - macOS: `brew install postgresql@17` 후 `brew services start postgresql@17`
   - Windows: [docs/백엔드/백엔드_로컬DB_Windows설치.md](../../docs/백엔드/백엔드_로컬DB_Windows설치.md) (설치·DB 생성·`.env` 설정까지)
2. DB 만들기: `createdb adguard` (Windows는 위 문서 2단계)
3. 프로젝트 최상위 폴더의 `.env.example`을 같은 폴더에 `.env`로 복사하고 `DATABASE_URL`을 자기 DB 주소로 바꾸기 (`.env`는 git에 올리지 않음). 로컬 프런트엔드를 다른 주소에서 실행한다면 `CORS_ORIGINS`에도 그 주소를 추가하기
4. 마이그레이션 적용: `uv run alembic upgrade head`

## 계정 만들기

- 개발용 테스트 계정: `uv run python -m app.seed_dev` (`APP_ENV=local`일 때만 실행됨)
  - `admin@adguard.local`, `marketing@adguard.local`, `legal@adguard.local` / 비밀번호 `adguard1234`
- 운영용 첫 ADMIN: `uv run python -m app.cli create-admin --email admin@회사.com --name 관리자`
  - 임시 비밀번호를 한 번만 보여 줍니다.

## 서버 실행과 AI 심의

```bash
uv run uvicorn app.main:app --reload
```

API 문서: `http://localhost:8000/docs` (업무 API 기본 경로: `/api/v1`). 백엔드만 실행해도 로그인과 DB 기반 조회는 사용할 수 있습니다. AI 심의 요청을 처리하려면 별도 Agent 접수 서버, 큐 워커, 검색 데이터·색인, 판정 모델을 준비해야 합니다.

루트 `.env`에서 백엔드의 `AGENT_TOKEN`, `AGENT_URL`을 설정하고, Agent에는 같은 `AGENT_TOKEN`과 백엔드 DB와 분리된 `AGENT_DATABASE_URL`을 설정합니다. 실제 판정에는 `AGENT_MODEL_BASE_URL`, `AGENT_MODEL_NAME`도 필요합니다. Agent 접수 서버와 워커는 **저장소 루트의 별도 터미널**에서 실행합니다. 전체 준비 순서와 명령은 [루트 README](../../README.md#local-setup), 요청·완료 통지와 재시도 규칙은 [Agent 연동 문서](../../docs/백엔드/백엔드_검토흐름_Agent연동.md#agent-접수-서비스-실행)를 따르세요. Agent를 실행하지 않으면 검토 작업이 완료되지 않습니다.

## 테스트

```bash
uv run pytest tests
```

- 테스트는 개발 DB(`adguard`)를 건드리지 않도록 `adguard_test` DB를 따로 씁니다. `.env`의 `DATABASE_URL`에서 DB 이름만 바꿔 쓰며, 테스트 DB가 없으면 자동으로 만듭니다. 다른 주소를 쓰려면 `TEST_DATABASE_URL`을 지정합니다. Agent 관련 테스트는 별도 `adguard_agent_test` DB를 씁니다.
- 진짜 Agent 대신 가짜 Agent를 끼워서 돌리므로 Agent 서버가 없어도 됩니다.
