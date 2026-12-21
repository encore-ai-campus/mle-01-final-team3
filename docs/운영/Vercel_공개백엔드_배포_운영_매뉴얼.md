# Vercel 프런트엔드·공개 백엔드 운영 매뉴얼

> **2026-12-21 변경:** `src/frontend/vercel.json`은 이제 Cloudflare 터널 대신 AWS 주소(`https://d3d1trx039lyri.cloudfront.net`)로 API 요청을 보낸다. 따라서 호스트 PC와 터널에 관한 2·3·5절은 이전 방식이다. Vercel 프로젝트 설정은 4절을 그대로 따른다. AWS 백엔드의 `CORS_ORIGINS`에는 실제 Vercel 주소가 들어 있어야 로그인된다. 이전 주소 `foodad-audit.vercel.app`은 2026-12-21 현재 배포가 없어 404를 반환한다.

기준일: 2026-12-09. 현재 구성은 **팀 시연용**이다. 프런트엔드는 Vercel에 배포하고, 한 대의 호스트 PC에서 실행하는 FastAPI를 Cloudflare Quick Tunnel로 공개한다. DB 접속 정보와 모델 키는 호스트 PC의 루트 `.env`에만 둔다. 팀원이 화면을 보는 데에는 각자 DB 터널이나 백엔드를 실행할 필요가 없다.

## 1. 요청 경로

```text
팀원 브라우저: https://foodad-audit.vercel.app
  └─ /api/v1/* → Vercel rewrite → Cloudflare HTTPS 터널
                                    └─ 호스트 PC 127.0.0.1:8000 (FastAPI)
                                           ├─ SSH 포워딩 127.0.0.1:5433 → 원격 PostgreSQL 5432
                                           └─ Agent 127.0.0.1:9000 → 판정 모델·Agent DB
```

브라우저의 API 기본 주소는 **`/api/v1`**이다. `src/frontend/vercel.json`은 `/api/:path*`를 터널의 **같은 경로** `/api/:path*`로 전달한 다음, 나머지 경로를 React 앱의 `/index.html`로 보낸다. 브라우저에서 API 요청도 Vercel 도메인으로 보내므로 로그인 세션 쿠키가 같은 사이트에서 사용된다. 백엔드는 요청의 `Origin`이 허용 목록에 있는지 별도로 검사한다.

현재 `vercel.json`에 들어간 Quick Tunnel 주소는 `https://households-ons-appliances-sample.trycloudflare.com`이다. **현재도 이 주소가 살아 있는지는 운영 시 확인해야 한다.** Quick Tunnel을 다시 만들면 주소가 바뀔 수 있으며, 주소가 바뀌면 `vercel.json` 수정·병합·Vercel 재배포가 필요하다. Quick Tunnel은 개발·시험용이고 가동 보장이 없다. 장기 운영에는 고정 호스트 이름을 쓰는 정식 Cloudflare Tunnel 또는 별도 HTTPS 백엔드 배포를 사용한다. [Cloudflare Quick Tunnel 안내](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

## 2. 호스트 PC 준비

1. 저장소를 최신 `main`으로 갱신한다. Vercel도 이 저장소의 Production Branch가 `main`인지 프로젝트 설정에서 확인한다.
2. 저장소 **최상위** `.env`를 준비한다. 실제 비밀번호·토큰·키는 팀의 안전한 전달 수단으로 받는다. `.env`를 Git에 추가하거나 채팅·스크린샷에 노출하지 않는다.
3. 원격 PostgreSQL을 쓰는 경우 호스트 PC에서 SSH 포워딩을 켜고 유지한다. SSH 별칭 `adguard-db` 설정 방법과 DB 접속 검증은 [공유 DB 가이드](공유DB_GCP_VM_pgvector.md#10-팀원이-db에-붙는-법-각자-pc)를 따른다.

   ```powershell
   ssh -N -L 5433:localhost:5432 adguard-db
   ```

4. 루트 `.env`의 관련 항목을 확인한다. 아래는 **형식 예시**이며 실제 비밀번호를 복사해 문서에 넣지 않는다.

   ```dotenv
   DATABASE_URL=postgresql+psycopg2://<사용자>:<비밀번호>@127.0.0.1:5433/<DB이름>
   AGENT_DATABASE_URL=postgresql://<사용자>:<비밀번호>@127.0.0.1:5433/<Agent_DB이름>
   CORS_ORIGINS=["https://foodad-audit.vercel.app","http://localhost:5173","http://127.0.0.1:5173"]
   COOKIE_SECURE=true
   AGENT_URL=http://127.0.0.1:9000
   VITE_USE_FIXTURES=false
   VITE_API_BASE_URL=http://localhost:8000/api/v1
   ```

   `VITE_API_BASE_URL`의 위 값은 **로컬 Vite 개발 서버용**이다. Vercel Production에는 별도의 `/api/v1` 값을 설정한다. `CORS_ORIGINS`는 JSON 배열 형식이며 Vercel의 정확한 주소를 포함해야 한다. 호스트의 쉘 환경변수 `CORS_ORIGINS`가 따로 설정돼 있다면 `.env`보다 우선할 수 있으므로 제거하거나 같은 값으로 맞춘다. `COOKIE_SECURE=true`는 HTTPS 로그인 세션용이다.

5. AI 심의를 시연할 경우 Agent와 모델 설정도 확인한다. `AGENT_TOKEN`은 백엔드와 Agent가 같은 값을 사용하고, Agent DB·모델 서버 주소와 모델명은 [Agent 연동 가이드](../백엔드/백엔드_검토흐름_Agent연동.md)를 따른다. **로그인 확인만 할 때에는 Agent가 없어도 된다.**

## 3. 호스트 서비스 실행 순서

각 명령은 **별도 터미널**에서 실행하고 시연 중에는 터미널과 호스트 PC, 인터넷 연결을 유지한다.

1. 원격 DB의 SSH 터널을 먼저 실행한다(위 2절). DB가 로컬이면 해당 단계는 생략한다.
2. `src/backend`에서 FastAPI를 **한 번만** 실행한다. 기존 8000번 프로세스가 남아 있으면 먼저 해당 백엔드 터미널에서 `Ctrl+C`로 종료한다. `.env`를 바꿨다면 반드시 실제로 8000번을 점유한 프로세스를 재시작한다.

   ```powershell
   cd src/backend
   Remove-Item Env:CORS_ORIGINS -ErrorAction SilentlyContinue
   uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

3. AI 판정이 필요하면 [Agent 연동 가이드](../백엔드/백엔드_검토흐름_Agent연동.md)의 방식으로 Agent 9000, 워커 및 판정 모델을 실행한다. Agent와 백엔드는 모두 호스트 PC에서 접근 가능해야 한다. `AGENT_BACKEND_BASE_URL`을 지정한다면 Agent가 접근할 수 있는 백엔드 주소를 사용한다.
4. `cloudflared.exe`가 있는 폴더에서 공개 터널을 실행한다.

   ```powershell
   .\cloudflared.exe tunnel --url http://127.0.0.1:8000
   ```

5. 출력된 `https://...trycloudflare.com` 주소가 `src/frontend/vercel.json`의 `destination` 호스트와 **같은지** 확인한다. 다르면 5절에 따라 주소를 갱신한다.

호스트 PC에서 8000번을 누가 사용 중인지 확인하려면 `Get-NetTCPConnection -LocalPort 8000 -State Listen`을 실행한다. 여러 백엔드 터미널을 동시에 실행하면 새 서버가 시작되지 않았는데도 이전 서버가 계속 응답할 수 있다.

## 4. Vercel 프로젝트 설정

기존 배포를 운영할 때는 Vercel 대시보드의 `foodad-audit` 프로젝트를 선택한다. 처음 구성할 때는 Vercel의 **Add New → Project → Import Git Repository**에서 이 GitHub 저장소를 연결하고 아래 항목을 설정한 뒤 배포한다. 이미 프로젝트가 있으면 중복으로 만들지 않고 기존 프로젝트의 설정을 확인한다. Vercel 도메인 `foodad-audit.vercel.app`이 Production 배포를 가리키는지도 확인한다.

| 위치 | 값 |
| --- | --- |
| Settings → Git | GitHub 저장소 연결, Production Branch `main` 확인 |
| Settings → Build and Deployment → Root Directory | `src/frontend` |
| Framework Preset / Build / Output | `Vite` / `npm run build` / `dist` |
| Settings → Environment Variables → **Production** | `VITE_USE_FIXTURES=false` |
| Settings → Environment Variables → **Production** | `VITE_API_BASE_URL=/api/v1` |

루트 `.env`는 Vercel로 자동 업로드되지 않는다. `VITE_*`는 브라우저 빌드에 포함되는 공개 값이므로 DB URL, 비밀번호, Agent 토큰, 모델 키를 Vercel의 `VITE_*` 변수에 넣지 않는다. 환경변수를 바꾼 뒤에는 **새 Production 배포 또는 Redeploy**가 필요하다. 배포가 끝나면 Deployments에서 Production의 최신 커밋과 상태를 확인한다. [Vercel 환경변수 안내](https://vercel.com/docs/environment-variables/managing-environment-variables), [Vercel 외부 rewrite 안내](https://vercel.com/docs/routing/rewrites)

현재 `CORS_ORIGINS` 예시는 **Production 도메인만** 허용한다. Vercel Preview 배포에서도 API를 시험하려면 실제 Preview 도메인을 백엔드 허용 목록에 추가하고 백엔드를 재시작해야 한다.

## 5. 터널 주소가 바뀌었을 때

1. 새 Quick Tunnel 주소의 `https://<새 주소>/api/v1/me`가 응답하는지 확인한다. 인증 전 `401`은 백엔드까지 도달했다는 뜻이다.
2. `src/frontend/vercel.json`의 `/api/:path*` 규칙에서 **호스트 이름만** 새 터널 주소로 바꾼다. 경로는 `https://<새 주소>/api/:path*` 형태를 유지한다. `/api/v1/me:path*`처럼 특정 API 경로를 덧붙이지 않는다.
3. 변경을 PR로 올려 `main`에 병합한다. Vercel Production 배포가 완료됐는지 확인한다.
4. `https://foodad-audit.vercel.app/api/v1/me`가 인증 전 `401`을 반환하는지 다시 확인한다.

터널 주소가 바뀔 때마다 프런트 배포가 필요한 구조이므로, 계속 운영할 계획이면 고정 HTTPS 주소로 전환한다.

## 6. 배포 확인 순서

아래 명령은 호스트 PC의 PowerShell 예시다. 로그인 비밀번호를 명령줄·로그에 넣지 않는다.

1. **백엔드와 DB 경로:** `http://127.0.0.1:8000/api/v1/me`가 로그인 전 `401`이면 서버에 도달한 것이다. 이것만으로 DB 연결까지 검증된 것은 아니다.
2. **백엔드 허용 출처:** 아래 응답이 `200 OK`이고 `access-control-allow-origin: https://foodad-audit.vercel.app`을 포함해야 한다.

   ```powershell
   curl.exe -i -X OPTIONS http://127.0.0.1:8000/api/v1/auth/login -H "Origin: https://foodad-audit.vercel.app" -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type"
   ```

3. **터널:** 출력된 터널 주소의 `/api/v1/me`가 인증 전 `401`인지 확인한다.
4. **Vercel 프록시:** `curl.exe -i https://foodad-audit.vercel.app/api/v1/me`가 인증 전 `401`인지 확인한다. 주소가 `/index.html`을 반환하면 API rewrite나 배포를 확인한다.
5. **실제 로그인:** `https://foodad-audit.vercel.app/login`에서 권한이 있는 시험 계정으로 로그인한다. 개발자 도구 Network의 `POST /api/v1/auth/login`이 성공하고 이어지는 `GET /api/v1/me`도 성공하는지 확인한다. 비밀번호와 세션 쿠키는 공유하지 않는다. 로그인 성공은 백엔드·원격 DB·쿠키 경로를 함께 확인한다.
6. **업무 흐름:** 역할별 메뉴와 검토함을 확인한다. 실제 AI 심의는 Agent·워커·모델이 준비된 경우에만 별도로 시험한다.

## 7. 장애 대응

| 증상 | 먼저 확인할 항목 |
| --- | --- |
| Vercel 화면이 시연 모드 | Production의 `VITE_USE_FIXTURES=false`, 최신 Production 배포, 브라우저 새로고침 |
| `Failed to fetch` 또는 `/api/v1/me`가 5xx | 호스트 PC·8000번 백엔드·`cloudflared` 실행 여부, 터널 주소와 `vercel.json`의 일치 여부 |
| 로그인에서 `허용되지 않은 주소에서 보낸 요청입니다`(403) | 실행 중인 **8000번** 서버의 `CORS_ORIGINS`에 `https://foodad-audit.vercel.app` 포함 여부. 6절 OPTIONS 검사 후 실제 점유 프로세스를 종료·재시작 |
| 로그인은 성공했는데 바로 로그아웃됨 | 브라우저 Network에서 로그인 응답의 `Set-Cookie` 및 다음 `/me` 요청의 쿠키 확인, 백엔드 `COOKIE_SECURE=true`, Vercel API 기본 주소 `/api/v1` 확인 |
| `USER_NOT_FOUND`·비밀번호 오류 | 출처 검사가 통과한 상태다. 서버가 읽은 `DATABASE_URL`, SSH 터널, 해당 DB의 계정·상태·로그인 유형 확인 |
| 검토 실행이 `FAILED` 또는 계속 대기 | 백엔드와 Agent 9000·워커·모델 설정, `AGENT_DATABASE_URL`, 완료 통지 주소를 [Agent 연동 가이드](../백엔드/백엔드_검토흐름_Agent연동.md)대로 확인 |

문제가 발생하면 **브라우저 요청 URL·HTTP 상태·응답 오류 코드·요청 시각**을 기록한다. 비밀번호, `Authorization` 헤더, 세션 쿠키, DB URL의 인증 부분은 기록에서 제외한다.

## 근거 파일

- [프런트 배포 rewrite](../../src/frontend/vercel.json)
- [Vite 루트 `.env` 로딩](../../src/frontend/vite.config.ts)
- [API 모드 선택](../../src/frontend/src/api/providerFactory.ts)
- [백엔드 환경설정](../../src/backend/app/core/config.py)
- [로그인 쿠키](../../src/backend/app/auth/router.py)
- [Origin 검사](../../src/backend/app/core/origin.py)
