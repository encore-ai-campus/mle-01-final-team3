# 식품 광고 심의 프런트엔드

React 19, TypeScript, Vite, Vitest 기반의 식품 광고 문구 심의 화면입니다. 목업 데이터로 화면을 확인하는 fixture 모드와 실제 백엔드에 요청하는 API 모드를 제공합니다.

로컬 설정은 저장소 최상위 `.env`에서 읽습니다. `src/frontend/.env.example`의 `VITE_API_BASE_URL`, `VITE_USE_FIXTURES`를 루트 `.env`에 설정하세요. Vite는 `VITE_` 접두사가 붙은 값만 브라우저에 노출합니다. 아래 명령은 `src/frontend`에서 실행합니다.

## 로컬 실행

```powershell
npm.cmd install
npm.cmd run dev
```

## 데이터 제공 모드

### Fixture 모드

목업 데이터와 화면 흐름을 확인할 때 사용합니다. 백엔드가 없어도 전체 시연 흐름을 실행할 수 있습니다.

```powershell
$env:VITE_USE_FIXTURES = "true"
npm.cmd run dev
```

시나리오는 URL의 `scenario` 파라미터로 선택할 수 있습니다. 예: `/reviews?scenario=LG-10`.

### API 모드

로컬 백엔드(`http://localhost:8000`)를 사용할 때 루트 `.env`에 다음 값을 설정하고 Vite를 다시 실행합니다. 백엔드의 API 경로는 `/api/v1`입니다.

```text
VITE_USE_FIXTURES=false
VITE_API_BASE_URL=http://localhost:8000/api/v1
```

API 모드에서는 로그인·계정 조회, 광고 검토 생성과 진행·보고서 조회, 추천 문구 요청·재검토, 검토함·법무 검토함, 관리자 사용자 관리 등을 백엔드 API에 연결합니다. `VITE_API_BASE_URL`이 비어 있으면 API Provider는 요청을 보내지 않고 `not-configured` 상태를 반환합니다. 실제 AI 판정에는 백엔드 외에 Agent 접수 서버·워커·검색 데이터·판정 모델도 필요합니다. 준비 순서는 [루트 README](../../README.md#local-setup)를 참고하세요.

`createRestApiContract`는 경로를 주입받는 별도 읽기 전용 목록 어댑터입니다. 현재 화면의 API 모드는 `RestReviewFlowApi`를 사용하며, 이 어댑터의 경로 설정을 요구하지 않습니다. `saveDraft`는 API 모드에서 아직 `not-configured`를 반환합니다. fixture 화면의 결과를 실제 판정 결과로 취급하지 마세요.

`VITE_*` 변수에는 비밀번호, 세션 비밀값, DB 접속 정보를 넣지 않습니다. 브라우저에 공개되는 값은 API의 공개 주소뿐입니다.

## 주요 화면 경로

- `/`: 대시보드
- `/checks/new`: 광고 문구 검사 입력
- `/checks/:checkId`: 검사 결과 및 추천 문구
- `/progress`, `/progress/:checkId`: 검사 진행 상태
- `/reviews`: 마케팅 검토함 목록
- `/reviews/:reviewId`: 문서 상세 및 업무 보고서
- `/reviews/:reviewId/reports/:reportStage`: 보고서 상세
- `/legal-submissions`, `/legal-submissions/:submissionId`: 법무 검토함 및 상세
- `/employees`, `/employees/new`, `/employees/:employeeId`: 관리자 사용자 목록·등록·상세
- `/account`, `/notifications`: 계정 및 알림
- `/login`, `/login/admin`: 로그인

## Vercel 배포 설정

실제 API를 연결한 팀 시연 배포의 준비·실행·검증·장애 대응은 [Vercel·공개 백엔드 운영 매뉴얼](../../docs/운영/Vercel_공개백엔드_배포_운영_매뉴얼.md)을 참고하세요.

- Root Directory: `src/frontend`
- Framework Preset: `Vite`
- Build Command: `npm run build`
- Output Directory: `dist`
- Install Command: `npm install`

`vercel.json`은 `/api/*` 요청을 Quick Tunnel 주소의 백엔드로 전달하고 그 외 경로를 React 앱으로 연결합니다. 터널 주소가 바뀌면 rewrite 대상도 갱신해야 합니다. 실제 API 배포에서는 Vercel Production에 `VITE_USE_FIXTURES=false`, `VITE_API_BASE_URL=/api/v1`을 설정하고 재배포합니다.

## 검증 명령

```powershell
npm.cmd test -- --run
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run build
```

## 운영 전 확인 항목

- 배포 시 공개 백엔드 주소, Vercel rewrite 대상, 백엔드의 `CORS_ORIGINS`
- 운영 계정 발급·초기화 절차와 실제 AI 판정에 필요한 Agent·모델·검색 데이터
- API 모드의 임시 저장처럼 아직 연결되지 않은 기능의 사용 범위
