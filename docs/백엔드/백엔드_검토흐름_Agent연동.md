# 백엔드 검토 흐름·Agent 연동

- 담당: 검토 흐름·AI 연동 담당
- 기준: API 설계서 v5.3 (3장 실행 상태, 6장 검토 흐름·연동 방향·결과 보고서 조회, 7장 실행 상태와 공통 오류) + Agent 담당과 정한 것(9장)
- 코드: `src/backend/app/reviews/`, `src/backend/app/agent/`
- 테스트: `src/backend/tests/` (가짜 Agent 기준, 218개 통과; 2026-12-03)

> 현재 첨부 정책: 업로드된 파일은 검토 건의 참고 자료로만 저장한다. Agent 작업 요청의 `attachments`는 항상 `[]`이며 AI 판정 입력에 파일을 사용하지 않는다. 검토·법무 상세 응답은 `attachments: [{attachmentId, filename, size}]`를 반환하고, 로그인한 직원은 아래 다운로드 API로 파일을 받을 수 있다. 법무 담당자는 해당 검토 건이 법무에 제출된 뒤에만 받을 수 있다. 아래 서명 URL 관련 설명과 과거 HTTP 연결 확인은 이전 연동 방식의 기록이다.

## 1. API 목록

| 방향 | API | 설명 | 성공 |
|---|---|---|---|
| 프론트 → 백엔드 | `POST /api/v1/attachments` | 파일 첨부 (.pdf·.xlsx·.docx) | 201 |
| 프론트 → 백엔드 | `GET /api/v1/attachments/{attachmentId}` | 검토 건에 연결된 첨부 다운로드 (직원 인증 필요) | 200 |
| 프론트 → 백엔드 | `POST /api/v1/reviews` | 신규 검토. 검토 건과 AI 심의 실행을 만든다 | 202 |
| 프론트 → 백엔드 | `GET /api/v1/reviews/{reviewId}` | AI 검토 보고서 | 200 |
| 프론트 → 백엔드 | `GET /api/v1/legal-submissions/{submissionId}` | 법무 상세·검토 건 첨부 목록 | 200 |
| 프론트 → 백엔드 | `GET /api/v1/reviews/{reviewId}/versions` | 버전 이력(마케팅): 보고서 전체와 버전별 법무 의견, 최신 버전부터 | 200 |
| 프론트 → 백엔드 | `GET /api/v1/legal-submissions/{submissionId}/versions` | 버전 이력(법무): 요청받은 버전까지. 상태를 바꾸지 않음 | 200 |
| 프론트 → 백엔드 | `POST /api/v1/reviews/{reviewId}/ra-runs` | AI 추천 요청 (RA_SUGGEST). 본문(선택)으로 강조할 내용·바탕 문구·추가 제품 정보를 받는다. [AI 추천 문구 API 명세](AI추천문구_API_명세.md) | 202 |
| 프론트 → 백엔드 | `POST /api/v1/reviews/{reviewId}/ra-runs/{runId}/recheck` | 추천 문구 [재작성] (RA_RECHECK). 본문 `{"text": "..."}`(선택)로 직접 수정한 문구를 보낼 수 있다 | 202 |
| 프론트 → 백엔드 | `POST /api/v1/reviews/{reviewId}/ra-runs/{runId}/dismiss` | 추천 문구 [닫기] | 200 |
| 프론트 → 백엔드 | `GET /api/v1/review-runs/{runId}` | 실행 상태 (폴링) | 200 |
| 프론트 → 백엔드 | `POST /api/v1/review-runs/{runId}/retry` | 실패한 실행 [다시 검토] | 202 |
| 프론트 → 백엔드 | `POST /api/v1/review-runs/{runId}/stop` | 추천 문구 생성 [중지]. FAILED / `STOPPED_BY_USER`로 확정하며, 그 뒤에 온 완료 통지는 409 | 200 |
| 백엔드 → Agent | `POST {AGENT_URL}/internal/v1/review-jobs` | 작업 요청 | 202 (이미 끝난 runId는 200) |
| Agent → 백엔드 | `POST /internal/v1/review-runs/{runId}/completion` | 완료 통지 | 200 |
| Agent → 백엔드 | `GET /internal/v1/attachments/{attachmentId}?expires=..&sig=..` | 이전 서명 URL 경로 (현재 작업 요청에서 발급하지 않음) | 200 |

- 202 응답에는 `Location: /api/v1/review-runs/{runId}` 헤더가 붙는다.
- 실행을 만드는 API(reviews, ra-runs, recheck, retry)는 `Idempotency-Key`를 받는다. 같은 키로 다시 보내면 처음 응답을 그대로 돌려주고 Agent에도 한 번만 보낸다.
- 백엔드 ↔ Agent 사이 인증은 양쪽 모두 `Authorization: Bearer {AGENT_TOKEN}`이다. 토큰을 바꾸는 동안에는 `AGENT_TOKEN_EXTRA`도 받는다 (7장 '서비스 토큰 교체').
- 길이 제한(DB 칼럼 길이): 제목 200자, 첨부 파일 이름 255자, 완료 통지 `error.code` 50자. 넘으면 422 VALIDATION_ERROR (`title`·`filename`·`error.code` INVALID).
- 재심의할 문구(`recheck`의 `text`)는 앞뒤 공백을 뺀 1~2,000자다. 빈칸이거나 넘으면 422. 본문이나 `text`를 보내지 않으면 첫 번째 AI 추천 문구로 재심의한다.
- 응답 시각은 한국시간 ISO 8601, 초 단위다 (예: `2026-11-27T09:45:16+09:00`). 모든 API 공통 규칙으로, `app/core/times.py`의 `to_kst()`로 바꾼다. 저장은 UTC 그대로이고, 오프셋 없이 받은 요청 시각은 한국시간으로 본다.

## 2. 실행 상태

```
POST /reviews · ra-runs · recheck · retry
        │  (202, QUEUED)
        ▼
     QUEUED ──(Agent가 작업 요청을 202·200으로 접수)──▶ RUNNING ──(완료 통지)──▶ SUCCEEDED / FAILED
        │                                           │
        └─(작업 요청 3번 모두 실패)─▶ FAILED          └─(실행을 만든 뒤 180초)─▶ FAILED
              AGENT_UNAVAILABLE                          RUN_TIMEOUT
```

| 단계 (stage) | 성공하면 저장되는 것 | 보고서 버전 |
|---|---|---|
| AI_SCREENING (AI 심의) | 보고서. 적합이면 법무 검토 요청(검토 대기)도 자동 생성 | v1 |
| RA_SUGGEST (추천 문구 생성) | `review_runs.suggestion` 추천 결과(문구 1~3개·정보 부족·통과한 문구 없음) 또는 가드레일 안내. 판정 없음 | 그대로 |
| RA_RECHECK (재심의) | 보고서. 심의한 문구 = 확인한 추천 문구 또는 사용자가 직접 수정한 문구. 적합이면 법무 검토 요청도 자동 생성 | +1 |

**적합이면 법무 검토로 자동 전환**: AI 심의·재심의 보고서가 적합이면, 완료 통지를 저장하는 같은 트랜잭션에서 그 보고서로 법무 검토 요청(검토 대기, 보낸 사람 = 작성자)을 만들고 활성 법무 담당자 전원에게 `SUBMISSION_RECEIVED` 알림을 보낸다 (`app/reviews/legal_handoff.py`). 마케팅 담당자가 [법무 검토 요청]·[요청 안 함]을 고르던 단계는 없다. 알림은 법무팀에만 보내고 작성자에게는 보내지 않는다(팀 결정). 자동 요청의 활동 로그(`LEGAL_SENT`)는 보낸 사람과 같은 작성자 이름으로 남긴다. 예전 값은 PR #33에서 삭제했다: 수동 요청 API `POST /reviews/{reviewId}/legal-submissions`(호출하면 404), `closeType=ENDED`(422), 목록 필터 `legalStatus=NOT_SENT`·`result=ENDED`(400 `INVALID_QUERY`), 버튼 값 `SEND_TO_LEGAL`·`END`, 할 일 카드 `sendToLegal`.

### 버튼 (allowedActions)

검토 건의 상태는 따로 저장하지 않고, 최근 실행·최신 보고서·최근 법무 요청에서 계산한다.
추천 문구로 바꿔 다시 심의받는 버튼의 화면 이름은 [재작성]이다 (예전 이름 [재심의]). 코드 값·API 경로·단계 이름(`RA_RECHECK`, 재심의)은 그대로다.

| 상태 | allowedActions |
|---|---|
| 끝남, 실행 중, 작성자가 아님 | `[]` |
| 심의·재심의 실패, 재시도 가능 (`retryable=true`이고 재시도 한도 전) | `RETRY_RUN` (+ 보고서가 있으면 `CANCEL`) |
| 심의·재심의 실패, 재시도 불가 (`retryable=false`) 또는 재시도 한도(최초 실행별 2회)를 다 씀 | `CANCEL` |
| 확인 대기 추천 문구 있음 (이어서 받은 추천이 실패해도 같음) | `RECHECK_SUGGESTION`([재작성]), `DISMISS_SUGGESTION`([닫기]). 이어서 추천 요청도 가능 |
| 추천 실패, 확인 대기 추천 문구 없음 | 추천 요청 전 버튼 (+ 재시도 가능하면 `RETRY_RUN`). 추천은 횟수 제한이 없다 |
| 최신 보고서로 법무 검토 대기·검토 중 (적합이면 자동 요청) | `[]` |
| 최신 보고서로 검토 의견 받음 | `PUBLISH`, `RUN_RA`, `CANCEL` |
| 부적합 | `RUN_RA`, `CANCEL` |

## 3. 백엔드 → Agent 작업 요청 예시

`POST {AGENT_URL}/internal/v1/review-jobs`, `Authorization: Bearer {AGENT_TOKEN}`.

### Agent 응답 (Agent 담당과 합의)

같은 runId가 다시 와도 Agent는 작업을 두 번 실행하지 않는다. 앞 요청의 응답이 중간에 끊기면 백엔드가 같은 runId로 다시 보내기 때문이다.

| Agent 쪽 상황 | Agent 응답 | 백엔드 처리 |
|---|---|---|
| 처음 받음, 또는 같은 runId를 이미 진행 중 | **202** | 접수. QUEUED → RUNNING |
| 이미 성공·실패했고 완료 통지도 보냄 | **200** + 현재 상태. 다시 실행하지 않음 | 접수로 보고 다시 보내지 않음. 200 본문은 쓰지 않음 (결과는 완료 통지로만 받는다) |
| 실행은 끝났는데 완료 통지를 못 보냄 | **200** + 현재 상태. 저장해 둔 같은 결과를 완료 통지로 다시 보냄 (설계서 기준. 지금 Supervisor는 자동으로 보내지 않고, 워커를 같은 `runId`로 다시 실행하면 보냄) | 위와 같음. 완료 통지가 오면 정상 저장 |
| 그 밖의 응답, 연결 오류, 10초 안에 응답 없음 | - | 같은 runId로 다시 보냄 (모두 3번). 3번 다 실패하면 FAILED / `AGENT_UNAVAILABLE` |

### Agent 접수 서비스 실행

Supervisor 실행 코드는 `src/supervisor/`에 둔다. 평가 산출물은 생성되면 `src/supervisor/Agent/`에 저장한다.

프로젝트 루트에서 아래 명령을 실행한다. 백엔드와 Agent는 같은 `AGENT_TOKEN`을 쓴다. `AGENT_TOKEN_EXTRA`가 있으면 토큰 교체 중 두 값을 모두 받는다.

```bash
uv run --no-project --with fastapi --with uvicorn --with python-dotenv --with psycopg2-binary uvicorn src.supervisor.main:create_app_from_env --factory --host 127.0.0.1 --port 9000 --env-file .env
```

접수 서비스는 `runId`를 키로 PostgreSQL에 처음 받은 요청을 저장한다. 주소는 `AGENT_DATABASE_URL`이고, 접수 서버와 실행 워커는 같은 주소를 쓴다. 다른 검토 건이나 단계에서 이미 접수한 `runId`를 재사용하면 409로 응답한다.

- 백엔드 DB와 나눈다. 같은 PostgreSQL 서버를 쓰더라도 Agent 전용 DB(예: `adguard_agent`)와 계정을 따로 만들고, 그 계정에는 백엔드 DB 권한을 주지 않는다. Agent와 백엔드는 HTTP(작업 요청·완료 통지)로만 주고받는다.
- 테이블 `review_jobs`는 Agent가 처음 실행할 때 직접 만든다. 백엔드 Alembic 마이그레이션에는 넣지 않는다.
- 테스트는 `adguard_agent_test` DB를 쓴다 (없으면 만든다). 루트 `tests/test_agent_review_jobs.py`는 `AGENT_TEST_DATABASE_URL`, 없으면 최상위 `.env`의 `DATABASE_URL` 서버를 쓴다.

실행 워커가 작업을 가져올 때 `QUEUED`를 `RUNNING`으로 바꾸고 다른 워커가 잡은 행은 건너뛰므로(`FOR UPDATE SKIP LOCKED`), 워커를 여러 대 띄워도 한 워커만 같은 작업을 받는다. 판정 결과가 나온 뒤에는 최종 상태와 완료 통지 본문을 같은 트랜잭션에 저장하고, 백엔드가 HTTP 200을 반환하면 저장한 통지 본문을 비운다. 판정 도중 실행이 끊기면 백엔드 타임아웃 후 새 `runId`로 다시 검토한다.

### 천연벌꿀 사례 한 건 연결

고정 결과 파일은 Neo4j에 적재한 천연벌꿀 처분 기록과 저장소에 있는 제8조제1항제3호 원문을 연결한다. 법령 적용 기준일은 위반 기록의 날짜인 `2026-04-14`다. 처분 레코드에는 처분일 `2026-11-16`, 공개일 `2026-12-14`가 표시되어 있다. 이 사례는 사후 확보한 광고 발췌를 내부 연동 검증에 사용한다. 워커는 단일 JSON의 `results`를 읽어 판정 모델 입력으로 변환하고, 인용한 후보의 `resultId`를 보고서 `evidenceId`에 기록한다. 사례집의 치매예방·건망증 표현은 그래프의 근거와 위반 코드 연결이 검수되면 별도로 평가한다. [천연벌꿀 고정 근거](../../data/agent_contract/natural_honey_fixed_evidence.json)

백엔드에서 제품명 `천연벌꿀 인터넷 광고`, 제품 분류 `GENERAL_FOOD`, 문구 `면역력 강화, 피로회복`으로 첨부 없이 최초 심의를 접수한다. Agent 접수 서버와 워커를 같은 `AGENT_DATABASE_URL`로 실행한다. 워커는 `AGENT_MODEL_BASE_URL`에 판정 모델의 OpenAI 호환 `/v1` 주소, `AGENT_MODEL_NAME`에 모델 이름을 사용한다. 모델에 인증이 필요하면 `AGENT_MODEL_API_KEY`를 설정한다. 백엔드 완료 통지의 기본 주소는 `http://127.0.0.1:8000`이며 `AGENT_BACKEND_BASE_URL`로 지정할 수 있다.

```bash
uv run --no-project --with pydantic --with httpx --with python-dotenv --with psycopg2-binary python -m src.supervisor.review_worker <runId> --search fixed
```

완료 통지 전송이 실패하면 동일한 명령으로 저장된 결과를 재전송한다. 저장한 결과가 있으면 판정 모델을 다시 호출하지 않는다. 이 워커에서 보고서가 HTTP 422로 거부되면 `INVALID_MODEL_OUTPUT` 실패 통지를 저장하고 보낸다. 실패 통지의 `message`는 아래 '실패 코드' 표 문구 그대로이고, 자세한 원인(파일 이름, 검색 상태, 모델 오류, 422 `fieldErrors`)은 워커 로그에 `심의 실패 runId=… code=… 원인=…` 형식으로만 남긴다. 표 문구와 코드가 같은지는 `tests/test_agent_failure_messages.py`가 확인한다.

`RA_SUGGEST` 작업은 같은 워커 명령으로 처리하되 검색·판정을 하지 않는다(`--search live`여도 검색기를 준비하지 않는다). `src/supervisor/suggestion.py`가 추천 전용 프롬프트에 원문(`text`), 최신 보고서(`baseReport`, 직전 심의 문구는 `reviewedText`), `initialReport`, `legalOpinion`을 넣고 `{text, rationale}` 구조화 출력만 받는다. 모델 연결은 판정과 같은 `AGENT_MODEL_*`를 쓴다. 성공 통지에는 `suggestion`만 담고, 추천 문구를 판정하거나 재심의를 만들지 않는다. 모델 호출 오류·미설정은 `MODEL_FAILED`, 형식이 틀리거나 직전 심의 문구·원문을 그대로 돌려준 출력은 `INVALID_MODEL_OUTPUT`, `baseReport.reviewedText`가 없으면 모델을 부르지 않고 `INTERNAL_ERROR`다. 로그는 `추천 실패 runId=… code=… 원인=…` 형식이다. 재전송·422 처리 규칙은 판정 경로와 같다.

### 판정 모델 연결 (RunPod vLLM, 2026-12-04)

- 연동 모델: Qwen2.5-7B-Instruct 기본 모델(`qwen25-base`). 12/04 검색 근거 평가(28건)에서 LoRA v1(`adguard-judge-v1`)은 적합 문구 7건을 모두 부적합으로 판정해(오탐 7/7) 연동에 쓰지 않는다. Qwen3-8B는 Qwen2.5와 비슷하고 응답이 느려(p95 9.5초, Qwen2.5 7.4초) 바꾸지 않는다.
- 응답 스키마: 조건부 응답 스키마 v3를 쓴다. `judge_with_http`가 요청마다 모델이 받은 근거로 스키마를 만들어, 판정·위반 코드·인용 근거가 서로 맞는 답만 생성되게 한다(부적합이면 그 코드를 허용하는 법령 근거를 첫 인용으로, 근거·사례는 각각 최대 2건). 같은 평가에서 운영 검사 거절이 11건(v1) → 0건(v3)이 됐다.
- 접속 방법은 둘 중 하나다. 키 값은 저장소·문서·메신저에 올리지 않는다.

| 방법 | Pod | Agent `.env` |
| --- | --- | --- |
| RunPod HTTP 프록시 | `export VLLM_API_KEY=$(openssl rand -hex 24)` 후 `VLLM_HOST=0.0.0.0 bash run.sh serve base`, Pod 설정에서 HTTP 포트 8000 노출 | `AGENT_MODEL_BASE_URL=https://<pod-id>-8000.proxy.runpod.net/v1`<br>`AGENT_MODEL_NAME=qwen25-base`<br>`AGENT_MODEL_API_KEY=`(Pod의 `VLLM_API_KEY`와 같은 값) |
| SSH 터널 | `bash run.sh serve base` (Pod 안 127.0.0.1에만 열림, 키 선택) | 로컬에서 `ssh -N -L 18000:127.0.0.1:8000 root@<Pod IP> -p <SSH 포트>`<br>`AGENT_MODEL_BASE_URL=http://127.0.0.1:18000/v1` (백엔드 기본 포트 8000과 겹치지 않게 18000) |

- `run.sh serve`는 `VLLM_HOST`가 127.0.0.1이 아니면 `VLLM_API_KEY` 없이 서버를 띄우지 않는다. 키는 명령줄이 아니라 환경 변수로 넘기고(vLLM이 `VLLM_API_KEY`를 읽음), 서버가 뜨면 키 없는 요청이 401로 막히는지 확인해 출력한다. `/health`는 키 없이 열려 있고 `/v1/*`만 키가 필요하다.
- 같은 셸에서 `bash run.sh eval-vllm …`을 실행하면 평가 스크립트도 `VLLM_API_KEY`를 Bearer로 붙인다. 키가 틀리면 HTTP 401로 바로 멈추고, `metrics.json`에는 키 값 없이 `auth` 항목만 남긴다.
- 연결 확인(로컬, DB·백엔드 없이): `uv run python scripts/check_agent_model.py`는 `.env`의 `AGENT_MODEL_*`로 인증 → 모델 목록 → 천연벌꿀 고정 근거 판정을 운영 코드(`fixed_review.evaluate` + `judge_with_http`)로 돌리고 결과와 응답 시간을 출력한다. `--repeat 5`는 같은 판정을 반복해 응답 시간과 결과가 매번 같은지 보고, `--live --text "…"`는 운영 검색기(v8.1 + 결합 검색 + 그래프)로 근거를 찾아 판정한다.

### 검색기로 판정 (기본값 `live`)

검색기 요청·응답은 [벡터 검색 설계서 v0.2](../검색/벡터_검색_설계_v0.2.md) §11 형식(`schemaVersion` `1.0`)이고, 같은 프로세스에서 [search_evidence 어댑터](../검색/search_evidence_어댑터.md)를 함수로 호출한다. 워커의 기본값은 `live`이며, `--search fixed`를 명시할 때만 위의 고정 근거 파일로 판정한다. 검색기 의존성(모델·색인)이 있는 루트 환경에서 실행한다.

```bash
uv run python -m src.supervisor.review_worker <runId> --index-version <색인 버전>
```

- 실행 전 준비: manifest와 같은 `data/data_chunking/text_chunks.jsonl`, 내려받은 KURE 임베딩 모델, 만들어 둔 색인(`scripts/build_dense_index.py`). `--index-version`을 빼면 검색기가 완성된 전체 색인 중 최신을 고른다. 검색기를 준비하지 못하면(색인 없음·모델 미설치 등) 작업을 처리하지 않고 종료한다. 단, 저장한 완료 통지를 재전송할 때는 검색기를 준비하지 않으므로 색인·모델이 없어도 같은 명령으로 다시 보낼 수 있다.
- 요청(`retrieval_request`): 문장 분리 전이라 광고 문구 전체를 문장 `s1`로 보낸다. 대상 `LEGAL_PROVISION`(5건)·`REFERENCE_CASE`(3건), `datePolicy=IN_FORCE`, `asOfDate`는 심의일(한국 시간), `requestId`는 `{runId}:s1`.
- 인정번호(개별인정형 상품 사실): 작업에 `recognitionNo`가 있고 `productCategory`가 `HEALTH_FUNCTIONAL_FOOD`일 때만 요청에 `product.identifiers.recognitionNo`와 대상 `PRODUCT_FACT`(5건)를 더한다. 백엔드가 `YYYY-N`으로 정규화해 보내고(건강기능식품이 아니면 접수 단계에서 422), 검색기는 구조화 레코드(`data/data_chunking/records/<문서ID>.jsonl`)를 읽는다. 확인된(`CONFIRMED`) 결과만 `productFacts`와 `FACT` 근거(`fact:{chunkId}`)로 모델에 들어가고, 모델이 인용하는 ID는 여전히 `law:`·`case:`뿐이다. 같은 인정번호가 서로 다른 원료를 가리키면 결과 없음(`NO_MATCH`)이다.
- 인정번호 조회 실패의 처리(현재 동작): Agent는 법령 대상의 실패만 `SEARCH_FAILED`로 본다. 원본 레코드가 없는 환경에서는 `PRODUCT_FACT` 대상이 `FAILED`(`SOURCE_NOT_FOUND`)로 보고되지만 실패 코드를 만들지 않으므로, 인정번호가 있어도 **상품 사실 없이 판정이 진행된다.** 인정번호 조회 실패를 심의 실패로 볼지는 아직 정하지 않았다.
- 응답은 `search_from_retrieval()`로 고정 근거와 같은 내부 형식으로 바꾸고 `fixed_review.evaluate_search()`로 판정한다. 판정·보고서 규칙과 실패 코드는 고정 근거와 같다. 검색기가 응답에 담은 실패 사유는 워커 로그에만 남긴다.

- 모델이 인용할 ID는 `law:{chunkId}`, `case:{chunkId}`다. 검색기의 `evidenceId`는 항상 null이라 Agent가 만든다.
- 위반 코드 후보(`allowedCodes`)는 Agent가 붙인다 (`src/supervisor/violation_codes.py`). 법 제8조제1항 제N호는 별표 1 제N호의 코드(제9·10호는 `법8-1-N`), 시행령 별표 1 행 청크는 청크 ID별 표(`data/agent_contract/annex1_violation_codes.json`)를 쓴다. 고시 「식품등의 부당한 표시 또는 광고의 내용 기준」 별표 1(한약의 처방명 및 유사 명칭)은 별표 1 제2호 가목을 구체화한 목록이라 `2-가`를 붙인다. 그 밖의 근거와 시행 전·폐지 근거(`SCHEDULED`, `EXPIRED`)에는 붙이지 않는다.
- 별표 1 표는 최신 `text_chunks.jsonl`에서 `python -m src.supervisor.build_annex1_code_map`으로 만든다. 청크 파일이 바뀌면 다시 만든다. 표가 없으면 별표 1 청크는 코드 근거로 쓰이지 않는다.
- 전체 `FAILED` 또는 법령 대상 `FAILED`, 검색기 호출 예외, 응답 형식 오류는 `SEARCH_FAILED`다. 법령 대상이 `NO_MATCH`면 참고 사례가 있어도 `NO_EVIDENCE`다.
- 확인: `tests/test_agent_retrieval_evidence.py`(어댑터 계약 모델로 요청·응답 검증, 실제 어댑터 응답 기록으로 보고서까지), 백엔드 `test_live_search_result_reaches_the_backend_report`(워커 → 백엔드 보고서).

### 필드

| 필드 | 값 |
|---|---|
| `schemaVersion`, `runId`, `reviewId`, `stage` | 실행 정보. stage는 AI_SCREENING·RA_SUGGEST·RA_RECHECK |
| `title`, `productCategory` | 제품명, 제품 분류 (HEALTH_FUNCTIONAL_FOOD·GENERAL_FOOD·CHILDREN_PREFERRED_FOOD) |
| `channel` | 게시 채널: DETAIL_PAGE·SNS·BANNER (필수) |
| `mainIngredients` | 원재료 배열 (제품에 표시된 전체 원재료). 50개, 한 항목 200자까지. 없으면 `[]` |
| `recognitionNo` | 기능성원료 인정번호(선택, 건강기능식품만). 백엔드가 `YYYY-N`(예: `2023-40`)으로 정규화해 보낸다. 없으면 `null`. Agent는 이 값으로 개별인정형 상품 사실을 조회한다 (아래 '검색기로 판정') |
| `netWeight`, `shelfLife` | 실제 내용량(예: `400g`), 실제 소비기한(예: `제조일로부터 6개월`). 둘 다 선택, 100자까지. 없으면 `null` (빈 문자열은 보내지 않는다). 세 단계 모두 같은 값 |
| `text` | 이번에 심의할 문구. AI 심의·AI 추천은 원문, 재심의는 [재작성]한 추천 문구 |
| `attachments[]` | 현재 항상 빈 배열 `[]`. 파일은 검토 건에만 보관하며 Agent에 전달하지 않는다. |
| `baseReportRunId`, `baseReport` | RA_SUGGEST·RA_RECHECK: 최신 보고서 (응답의 `report`와 같은 형식). AI 심의는 null |
| `initialReport` | RA_SUGGEST만: 최초 AI 심의 보고서(v1, `baseReport`와 같은 형식). 최신 보고서가 v1이면(재심의 전) null. 다른 단계는 null |
| `legalOpinion` | RA_SUGGEST만: 최신 보고서로 법무 검토 의견을 받았으면 그 내용, 아니면 null |

### AI_SCREENING

```json
{
  "schemaVersion": "1.0",
  "runId": "run_001",
  "reviewId": "revw_001",
  "stage": "AI_SCREENING",
  "title": "면역력 강화 음료 광고",
  "productCategory": "GENERAL_FOOD",
  "channel": "DETAIL_PAGE",
  "mainIngredients": ["홍삼", "비타민C"],
  "recognitionNo": null,
  "netWeight": "400g",
  "shelfLife": "제조일로부터 6개월",
  "text": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
  "attachments": [
    {"attachmentId": "att_001", "filename": "근거자료.pdf",
     "url": "http://localhost:8000/internal/v1/attachments/att_001?expires=1795688778&sig=..."}
  ],
  "baseReportRunId": null,
  "baseReport": null,
  "initialReport": null,
  "legalOpinion": null
}
```

### RA_SUGGEST

`text`는 원문이다. 최신 보고서(`baseReport`)에 직전 검토 문구(`reviewedText`)와 그 리젝 근거(`findings[]`)가 있다. 재심의를 한 번 이상 거친 뒤(최신이 v2 이상)에는 최초 원문의 리젝 근거를 볼 수 있게 `initialReport`(v1)도 보낸다.

```json
{
  "schemaVersion": "1.0", "runId": "run_004", "reviewId": "revw_001", "stage": "RA_SUGGEST",
  "title": "면역력 강화 음료 광고", "productCategory": "GENERAL_FOOD",
  "channel": "DETAIL_PAGE", "mainIngredients": ["홍삼", "비타민C"],
  "text": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
  "attachments": [],
  "baseReportRunId": "run_003",
  "baseReport": {"runId": "run_003", "stage": "RA_RECHECK", "version": 2,
                 "reviewedText": "하루 한 포, 맛있게 즐기는 건강한 습관.",
                 "decision": "UNSUITABLE", "summary": "...", "improvementNote": "...", "findings": ["..."]},
  "initialReport": {"runId": "run_001", "stage": "AI_SCREENING", "version": 1,
                    "reviewedText": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
                    "decision": "UNSUITABLE", "summary": "...", "improvementNote": "...", "findings": ["..."]},
  "legalOpinion": null,
  "emphasisPoints": ["원재료", "맛"],
  "baseCopy": null,
  "previousSuggestions": ["앞에서 추천한 문구"],
  "additionalProductInfo": {"MAIN_INGREDIENT": "여주 추출액 100%"},
  "skippedInfo": ["ORIGIN_MANUFACTURING"]
}
```

아래 다섯 필드는 `RA_SUGGEST`에만 있고, 값이 없어도 항상 보낸다.

- `emphasisPoints`: `원재료`, `맛`, `섭취 편의`, `제조 방식`, `제품 특징`, `인정 기능성`(건강기능식품만). 고르지 않으면 `[]`
- `baseCopy`: 바탕 문구. 새로 추천받으면 `null`
- `previousSuggestions`: 이 검토 건에서 앞서 추천한 문구 전부
- `additionalProductInfo`: 키는 `neededInfo` 코드 5개. 지금까지 저장한 값과 이번에 입력한 값을 합쳐 보낸다
- `skippedInfo`: 사용자가 [이 내용 빼고 추천받기]로 뺀 `neededInfo` 코드. 광고 원문에 있는 주장이라도 이 정보에 기대는 주장은 빼고 만들고, 같은 코드로 다시 `NEEDS_INFO`를 보내지 않는다. `additionalProductInfo`에 값이 있는 코드는 넣지 않는다. 없으면 `[]`

### RA_RECHECK

`text` 자리에 마케팅 담당자가 [재작성]한 추천 문구가 들어간다 (`review_runs.input_text`에 저장). 이 실행을 재시도해도 같은 추천 문구를 보낸다.

```json
{
  "schemaVersion": "1.0", "runId": "run_003", "reviewId": "revw_001", "stage": "RA_RECHECK",
  "text": "하루 한 포, 맛있게 즐기는 건강한 습관.",
  "baseReportRunId": "run_001", "baseReport": {"...": "..."}, "initialReport": null, "legalOpinion": null
}
```

## 4. Agent → 백엔드 완료 통지 예시

`POST /internal/v1/review-runs/{runId}/completion`, `Authorization: Bearer {AGENT_TOKEN}`.

### 성공 (AI_SCREENING·RA_RECHECK): report

```json
{
  "schemaVersion": "1.0",
  "reviewId": "revw_001",
  "runStatus": "SUCCEEDED",
  "report": {
    "decision": "UNSUITABLE",
    "summary": "일반식품에 기능성 표현이 있습니다.",
    "improvementNote": "‘면역력 개선’ 같은 기능성 표현을 빼 주세요.",
    "findings": [
      {
        "sentenceId": "s1",
        "text": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
        "decision": "UNSUITABLE",
        "rationale": "일반식품은 면역력 개선 등 기능성을 표시할 수 없습니다.",
        "violationCode": "3",
        "sources": [
          {"title": "식품 등의 표시·광고에 관한 법률", "reference": "제8조 제1항", "url": null,
           "lawText": "누구든지 ...", "noticeNo": null, "effectiveDate": null}
        ],
        "referenceCases": [
          {"title": "일반식품 면역 기능성 표방 광고", "summary": "시정명령", "caseRef": null, "caseDate": null, "url": null}
        ],
        "alternativeText": "맛과 원료 중심으로 표현해 보세요."
      }
    ]
  }
}
```

### 성공 (RA_SUGGEST): suggestion 또는 reply

추천 결과는 `suggestion`, 가드레일 거절은 `reply`에 담고 둘 중 하나만 보낸다. 형식은 `scripts/chatbot_agent_schema.py`와 같다.

```json
{"schemaVersion": "1.0", "reviewId": "revw_001", "runStatus": "SUCCEEDED",
 "suggestion": {"outcome": "SUGGESTED", "reason": "기능성 표현을 뺐습니다.",
                "items": [{"text": "하루 한 포, 맛있게 즐기는 건강한 습관.", "reason": "섭취 습관 중심으로 바꿨습니다."}],
                "neededInfo": [], "excluded": []}}
```

```json
{"schemaVersion": "1.0", "reviewId": "revw_001", "runStatus": "SUCCEEDED",
 "reply": {"type": "REJECTED", "reason": "PRIVACY", "message": "개인정보가 포함된 입력은 처리할 수 없습니다."}}
```

- 시스템 오류는 `suggestion.outcome`이 아니라 아래 '실패' 형식으로 보낸다. `outcome: "FAILED"`는 422다.
- 예전 형식 `{"text": "...", "rationale": "..."}`도 Agent가 새 형식으로 바뀔 때까지 받는다.

### 실패

```json
{"schemaVersion": "1.0", "reviewId": "revw_001", "runStatus": "FAILED",
 "error": {"code": "SEARCH_FAILED", "message": "근거 자료를 검색하지 못했습니다. 잠시 후 다시 검토해 주세요.", "retryable": true}}
```

Agent가 보내는 코드와 `message`는 아래 '실패 코드' 표에 정해져 있다. `message`는 화면에 그대로 보이므로 한국어 문장으로 쓰고, 서버 주소·토큰·스택 같은 내부 정보는 넣지 않는다.

- `retryable=true`: 일시적 문제. 화면에 [다시 검토]가 나온다 (재시도 한도 전까지).
- `retryable=false`: 입력 문제라 다시 해도 같은 결과. [심의 취소]만 나오고 retry는 409다.

#### 실패 처리 규칙

- 백엔드는 `error.code`를 해석하지 않는다. 받은 값을 저장해 실행 상태·보고서 조회 응답에 그대로 보여 주고, 버튼은 `retryable`과 재시도 횟수로만 정한다.
- [다시 검토]는 새 runId를 만들고 attempt가 1 늘어난다. 재심의(RA_RECHECK)를 재시도하면 같은 추천 문구로 다시 심의한다.
- 재시도는 최초 실행별 2회(attempt 3)까지다. 한도를 다 쓴 실패는 `retryable=true`여도 [심의 취소]만 보이고, retry를 보내면 409 `RETRY_LIMIT_REACHED`다.
- AI 추천 요청은 재시도가 아니라 새 실행이라 횟수 제한이 없다 (attempt 1부터).
- AI 추천(RA_SUGGEST)이나 재심의가 실패해도 기존 보고서는 그대로 남는다.

#### 실패 코드

설계서 7장. 백엔드가 붙이는 코드는 `RUN_TIMEOUT`·`AGENT_UNAVAILABLE` 두 개이고, Agent는 아래 7개 코드 중 하나로 실패를 통지한다.

| error.code | 보내는 쪽 | 언제 | message | retryable |
|---|---|---|---|---|
| `RUN_TIMEOUT` | 백엔드 | 실행을 만든 뒤 180초 안에 완료 통지 없음 (조회할 때 확정) | 검토 시간이 초과되었습니다. 다시 검토해 주세요. | `true` |
| `AGENT_UNAVAILABLE` | 백엔드 | 작업 요청 3번 실패 (연결 오류·응답 없음·202·200이 아님) | AI 검토 서버에 연결하지 못했습니다. 다시 검토해 주세요. | `true` |
| `ATTACHMENT_DOWNLOAD_FAILED` | Agent | 첨부 내려받기의 일시적 실패: 서명 URL 만료, 네트워크 오류, 파일 서버 5xx | 첨부 파일을 내려받지 못했습니다. 다시 검토해 주세요. | `true` (다시 검토하면 새 실행·새 URL) |
| `SEARCH_FAILED` | Agent | 법령·사례 검색(벡터 검색·GraphRAG) 서버 오류·시간 초과 | 근거 자료를 검색하지 못했습니다. 잠시 후 다시 검토해 주세요. | `true` |
| `MODEL_FAILED` | Agent | 판정 모델·추천 문구 생성 모델 호출 오류·시간 초과·호출 한도 초과 | AI 판정 중 오류가 발생했습니다. 잠시 후 다시 검토해 주세요. | `true` |
| `INVALID_MODEL_OUTPUT` | Agent | Agent 안에서 다시 시도해도 모델 결과가 보고서 규칙에 맞지 않음 (필수 항목 누락, 부적합인데 출처 없음, 목록에 없는 위반 유형 코드 등) | AI 검토 결과를 정리하지 못했습니다. 다시 검토해 주세요. | `true` |
| `INTERNAL_ERROR` | Agent | 위에 해당하지 않는 Agent 내부 오류 | 검토 중 오류가 발생했습니다. 다시 검토해 주세요. | `true` |
| `INVALID_INPUT` | Agent | 첨부 파일 자체의 문제: 손상, 지원하지 않는 형식, 내용을 읽을 수 없음 | 첨부 파일을 읽을 수 없습니다. 심의를 취소하고 파일을 확인해 새로 요청해 주세요. | `false` |
| `NO_EVIDENCE` | Agent | 검색은 끝났지만 판정에 필요한 법령 근거가 없음: 보완 검색 뒤에도 법령 검색이 `EMPTY`·`NO_MATCH`, 고정 근거가 이 광고 문구와 맞지 않음 | 판정에 필요한 법령 근거를 찾지 못했습니다. 심의를 취소하고 문구를 확인해 새로 요청해 주세요. | `false` (다시 검토해도 같은 결과) |

- `code`는 영문 대문자와 `_`, 50자 이내. 목록에 없는 코드가 필요하면 먼저 공유한 뒤 설계서와 이 표에 추가한다. 백엔드는 코드를 검사하지 않으므로 모르는 코드도 저장·표시된다.
- `message`는 500자 이내 (넘으면 잘림). 자세한 원인은 Agent 로그에 `runId`와 함께 남긴다.
- 완료 통지가 422를 받으면 실패 코드가 아니라 `fieldErrors`대로 고쳐서 다시 보낸다. 그래도 고칠 수 없으면 `INVALID_MODEL_OUTPUT`으로 실패를 통지한다.

### 응답 (200)

실행 상태 조회(`GET /review-runs/{runId}`)와 같은 모양이다.

```json
{"reviewId": "revw_001", "runId": "run_001", "stage": "AI_SCREENING", "runStatus": "SUCCEEDED", "attempt": 1,
 "updatedAt": "2026-11-26T19:16:19+09:00", "startedAt": "2026-11-26T19:16:18+09:00",
 "finishedAt": "2026-11-26T19:16:19+09:00", "error": null}
```

### 제품 사실 확인과 게시 (2027-01-01)

기존 필드와 상태는 그대로다. 아래는 모두 선택 필드이고, 없으면 예전과 같이 처리한다. 켜는 방법은 [제품 사실 검증 배포](../운영/제품_사실_검증_배포.md)에 있다.

| 방향 | 필드 | 내용 |
| --- | --- | --- |
| Agent → 백엔드 완료 통지 | `verification` | `states`(문구마다 `VERIFIED`·`DRAFT`), `version`(근거 해시) |
| Agent → 백엔드 완료 통지 | `claimRecords` | 문구가 제품에 대해 한 말과 근거. 백엔드가 문구 해시와 등록 정보로 다시 확인한다 |
| 백엔드 → 화면 (법무 상세, 작성자 상세의 `legal`) | `factEvidence` | `{items: [{text, registered, needed, evidence}], confirmed}`. 증빙으로 확인할 말이 없으면 `null` |
| 화면 → 백엔드 `POST /legal-submissions/{submissionId}/opinion` | `factEvidence` | `[{text, evidence}]`. 목록에 없는 말이면 422, 확인할 내용이 없는 보고서면 409 |
| 화면 → 백엔드 검토 종료 요청 | `publishedText` | 게시할 문구. 심의한 문구와 다르면 409. `PUBLISH_FACT_CHECK=required`면 게시할 때 필수다 |

- `factEvidence.evidence`는 법무가 무엇으로 확인했는지 적은 이력이다. **적은 내용이나 증빙이 진짜인지는 시스템이 확인하지 않는다.**
- 이력은 보고서 버전과 문구에 묶인다. 문구나 제품 정보가 바뀌면 다시 확인해야 한다.
- 검토 의견을 받았어도 판정이 부적합이거나 제품 사실을 확인하지 못했으면 `allowedActions`에 `PUBLISH`가 없다.

## 5. 보고서 저장 형식

`reports` 테이블 (실행 1번 = 보고서 1개, `(review_id, version)` UNIQUE)

| 칼럼 | 값 |
|---|---|
| `run_id` (PK) | 완료 통지를 보낸 실행 |
| `stage` | AI_SCREENING 또는 RA_RECHECK |
| `version` | 같은 검토 건의 직전 버전 + 1, 처음은 1. **백엔드가 채운다** |
| `reviewed_text` | 이 버전에서 심의한 문구. AI 심의는 원문(`reviews.text`), 재심의는 [재작성]한 추천 문구. **백엔드가 채운다** |
| `decision`, `summary`, `improvement_note` | 완료 통지의 report 값 |
| `findings` (JSONB) | 완료 통지의 `report.findings[]`를 camelCase 그대로 저장 |

- 추천 문구 생성(RA_SUGGEST)은 보고서를 만들지 않는다. `review_runs.suggestion`에 추천 결과를 저장한다 (모양은 `app/reviews/suggestions.py`). 추천 문구가 있으면 status가 PENDING → RECHECKED(재심의) 또는 DISMISSED(닫기)로 바뀐다. 요청 내용은 `review_runs.suggest_request`, 추가 제품 정보는 `reviews.additional_product_info`에 저장한다.
- Agent가 `version`·`reviewedText`를 보내도 무시한다.
- 재심의 문구: [재작성]할 때 추천 문구를 `review_runs.input_text`에 저장하고, 재시도하면 그대로 복사한다. 재심의 보고서의 `reviewed_text`도 이 값이다. 다른 단계는 null.
- `attachments.content_type`: 파일 종류 `pdf`·`xlsx`·`docx`. Agent가 내려받을 때 MIME 타입(`application/pdf` 등)으로 바꿔 응답한다.

## 6. 완료 통지 검증 규칙

어기면 **422 VALIDATION_ERROR**이고, `fieldErrors`에 어긴 곳을 모두 담는다.

| 규칙 | fieldErrors 예 |
|---|---|
| 공통 필수: schemaVersion, reviewId, runStatus | `schemaVersion` REQUIRED |
| schemaVersion은 `"1.0"`만 | `schemaVersion` INVALID |
| SUCCEEDED → report 필수, error 없음 | `report` REQUIRED, `error` INVALID |
| RA_SUGGEST의 SUCCEEDED → report 대신 suggestion 또는 reply 하나 | `suggestion` REQUIRED, `report`·`reply` INVALID |
| FAILED → error 필수, report·suggestion 없음 | `error` REQUIRED, `report` INVALID |
| report 필수: decision, summary, findings(1개 이상) | `report.findings` REQUIRED |
| 문장 필수: sentenceId, text, decision, rationale, sources(배열), referenceCases(배열) | `report.findings[0].rationale` REQUIRED |
| 출처 필수: title, reference / 참고 사례 필수: title, summary | `report.findings[0].sources[0].reference` REQUIRED |
| suggestion 필수: outcome, reason | `suggestion.reason` REQUIRED |
| SUGGESTED → items 1~3개 (문구는 2,000자까지), neededInfo 없음 | `suggestion.items` REQUIRED / INVALID |
| NEEDS_INFO → neededInfo 1개 이상, items 없음 | `suggestion.neededInfo` REQUIRED |
| SUGGESTION_UNSAFE → excluded 1개 이상, items 없음 | `suggestion.excluded` REQUIRED |
| reply 필수: type(`REJECTED`), reason(`PRIVACY`·`HARMFUL`), message | `reply.reason` INVALID |
| error 필수: code, message, retryable | `error.retryable` REQUIRED |
| error.code는 50자까지 (message는 500자에서 자름) | `error.code` INVALID |
| 전체 판정: 한 문장이라도 UNSUITABLE이면 UNSUITABLE | `report.decision` INVALID |
| 부적합 문장은 sources 1개 이상 | `report.findings[0].sources` REQUIRED |
| 부적합 문장은 violationCode 필수, 부록 D 코드만 | `report.findings[0].violationCode` REQUIRED / INVALID |
| 적합 문장의 violationCode는 null | `report.findings[0].violationCode` INVALID |

- 빈 값 = 누락, null, 빈 문자열, 공백만 있는 문자열 → REQUIRED.
- null을 허용하는 필드(improvementNote, alternativeText, sources[].url·lawText·noticeNo·effectiveDate, referenceCases[].caseRef·caseDate·url)에 빈 문자열을 보내면 INVALID다. 값이 없으면 null로 보낸다.
- `sources[]`의 `documentId`, `chunkId`, `evidenceId`, `sourcePage`, `sourceSpan`, `documentVersion`은 원문 추적용 선택 필드다. 누락 또는 `null`을 허용한다. `sourcePage`는 1 이상의 정수이고, 나머지는 공백만으로 구성되지 않은 문자열이다.
- Agent는 판정에서 선택한 근거를 실제 검색 결과와 대조한 뒤 후보의 `id`를 `evidenceId`, `source.sourceChunkId`를 `chunkId`로 보낸다. `documentId`, `sourcePage`, `sourceSpan`은 후보의 `source`에서 가져온다. `documentVersion`은 해당 `documentId`의 문서 버전을 사용한다. [문서 레지스트리](../../data/document_registry.csv)
- 422를 받은 실행은 상태가 그대로라서 고쳐서 다시 보내면 저장된다.

## 7. 오류 처리 규칙

| 상황 | 백엔드 처리 |
|---|---|
| 작업 요청이 연결 오류·응답 없음·202·200이 아님 | 같은 runId로 다시 보낸다 (1초 간격, 모두 3번). 3번 다 실패하면 FAILED / `AGENT_UNAVAILABLE` (retryable=true) |
| 작업 요청에 Agent가 200 (이미 끝난 runId) | 접수로 보고 다시 보내지 않는다. 결과는 완료 통지로 받는다 |
| 실행을 만든 뒤 180초 안에 완료 통지 없음 | FAILED / `RUN_TIMEOUT` (retryable=true). QUEUED도 포함 |
| 완료 통지의 토큰이 없거나 틀림 | 401 UNAUTHENTICATED |
| 없는 runId, 또는 reviewId가 실행과 다름 | 404 NOT_FOUND |
| 이미 확정된 실행에 같은 runStatus로 다시 옴 (중복) | 200. 처음 결과 그대로 두고 다시 처리하지 않음 |
| 이미 확정된 실행에 다른 runStatus가 옴 | 409 STATE_CONFLICT |
| 시간 초과 뒤 늦게 SUCCEEDED가 옴 (지연) | 409 STATE_CONFLICT. RUN_TIMEOUT을 덮어쓰지 않음 |
| 202보다 완료 통지가 먼저 옴 | 정상 처리 (QUEUED → SUCCEEDED, startedAt도 기록) |
| 재시도: 최신 실패 실행이 아님 / 실행 중 | 409 STATE_CONFLICT |
| 재시도: retryable=false | 409 STATE_CONFLICT |
| 재시도: 최초 실행별 2회를 다 씀 (attempt 3) | 409 RETRY_LIMIT_REACHED. 이 실패에는 [다시 검토]를 보이지 않고 [심의 취소]만 보인다 |
| 실행을 만들 때 실행 중인 실행이 이미 있음 | 409 STATE_CONFLICT. 검토 건 행을 잠근 뒤 확인한다. 이 확인을 빠뜨린 경로가 있어도 DB 인덱스 `uq_review_runs_one_active`가 막고, 그때도 500이 아니라 409로 답한다 |

- Agent가 완료 통지를 보냈는데 응답을 못 받았으면 같은 내용으로 다시 보내면 된다 (중복은 200).
- 시간 초과는 따로 돌아가는 작업 없이, 실행·보고서를 조회하거나 완료 통지를 받을 때 확인해서 확정한다. 상태는 API로만 보이므로 결과는 같다.
- 목록·대시보드처럼 여러 건을 보여 주는 API는 조회 전에 `app/reviews/runs.py`의 `expire_overdue_runs(db)`를 한 번 부른다. 그래야 180초가 지난 실행이 "검토 중"으로 남지 않는다.

### 서비스 토큰 교체

같은 토큰을 양방향으로 쓰므로, 서비스를 멈추지 않고 바꾸려면 교체하는 동안 이전 토큰과 새 토큰을 둘 다 받는다. 토큰은 양쪽 서버의 `.env`에만 두고 git·메신저에 올리지 않는다. 노출이 의심되면 바로 이 절차로 바꾼다.

| 단계 | 백엔드 `.env` | Agent |
|---|---|---|
| 평소 | `AGENT_TOKEN=이전`, `AGENT_TOKEN_EXTRA=` (비움) | 이전 토큰으로 보내고 받음 |
| 1. 새 토큰을 받는 토큰에 추가 | `AGENT_TOKEN=이전`, `AGENT_TOKEN_EXTRA=새` | 이전·새 토큰 모두 받음 |
| 2. 보내는 토큰을 새 토큰으로 | `AGENT_TOKEN=새`, `AGENT_TOKEN_EXTRA=이전` | 새 토큰으로 보냄 |
| 3. 이전 토큰 지우기 (2단계 뒤 10분 이상 지나서) | `AGENT_TOKEN=새`, `AGENT_TOKEN_EXTRA=` (비움) | 이전 토큰을 받지 않음 |

- 백엔드는 `.env`를 바꾼 뒤 서버를 다시 시작해야 적용된다.
- 백엔드: `AGENT_TOKEN`으로 작업 요청을 보내고 첨부 URL에 서명한다. 완료 통지와 첨부 다운로드는 `AGENT_TOKEN`·`AGENT_TOKEN_EXTRA` 둘 다 받는다.
- 3단계를 10분 뒤에 하는 이유: 2단계 직전에 이전 토큰으로 서명한 첨부 URL이 10분 동안 유효하기 때문이다.
- 다음 단계로 넘어가기 전에 양쪽이 이전 단계를 마쳤는지 확인한다.

### 서명 URL과 로그

- 서버 접속 로그(uvicorn)는 첨부 다운로드 주소의 서명을 `sig=***`로 가려서 남긴다 (`app/reviews/attachments.py`의 `HideSignature`, `app/main.py`에서 붙임).
- Agent도 로그와 오류 메시지에 전체 URL 대신 `attachmentId`만 남긴다.

## 8. 확인 결과

### 가짜 Agent 테스트 (`pytest tests`, 2026-12-03 기준 218개 통과)

진짜 Agent 대신 작업 요청을 기록만 하는 가짜 Agent를 끼우고, 완료 통지는 테스트가 Agent 대신 보낸다.

| 구분 | 확인한 것 | 파일 |
|---|---|---|
| 정상 완료 | 202 + Location, 작업 요청 본문(channel·mainIngredients 포함), QUEUED → RUNNING → SUCCEEDED, 보고서 v1, 버튼, REPORT_VIEWED 로그 | test_review_flow.py |
| AI 추천·재심의 | 추천 문구 저장·팝업 버튼, [재작성] 시 추천 문구로 작업 요청, v2·reviewedText·previousReport, 알림 RA_SUGGESTED·RA_COMPLETED, [닫기] 후 버튼 복귀, 검토 의견이 legalOpinion으로 전달, 재심의 뒤 AI 추천에 initialReport(v1) 전달 | test_review_flow.py |
| 법무 자동 전환 | AI 심의·재심의가 적합이면 법무 검토 요청이 한 번 자동 생성(보낸 사람 = 작성자, 법무팀 알림), 부적합이면 없음, 같은 완료 통지가 다시 와도 하나, 마케팅 버튼 없음, 재심의 적합은 새 보고서로 새 요청, 자동 요청 활동 로그 `LEGAL_SENT`(작성자), 수동 요청 API 404, `closeType=ENDED` 422, 삭제된 필터 값 400 | test_legal_flow.py, test_review_flow.py, test_lists_dashboard.py |
| 실패 | retryable=true(SEARCH_FAILED·ATTACHMENT_DOWNLOAD_FAILED) → RETRY_RUN, false(INVALID_INPUT) → CANCEL만, AI 추천 실패 시 보고서 유지 | test_run_failures.py |
| Agent 응답 | 작업 요청에 202·200 → 접수(다시 보내지 않음, RUNNING), 400·401·409·500·503 → 실패로 보고 재전송 | test_agent_integration.py |
| 토큰 교체 | AGENT_TOKEN_EXTRA가 있으면 두 토큰 모두 200, 모르는 토큰 401, 토큰이 없으면 모두 401, 보내는 토큰을 바꿔도 이전 토큰으로 서명한 첨부 URL은 유효(EXTRA를 비우면 401) | test_agent_integration.py |
| 로그 | 접속 로그의 `sig=` 값 → `***`, 다른 주소는 그대로, uvicorn.access 로거에 필터가 붙어 있음 | test_agent_integration.py |
| 재시도 | 새 runId·attempt+1, 최초 실행별 2회 한도(409 RETRY_LIMIT_REACHED), 최신 실패 실행만, 재심의 재시도는 같은 추천 문구, 한도를 다 쓰면 버튼은 [심의 취소]만(보고서 없는 첫 심의 실패·AI 추천 실패 모두) | test_run_failures.py |
| Agent 연결 불가 | 같은 runId로 3번 보낸 뒤 AGENT_UNAVAILABLE, 재시도하면 정상 | test_run_failures.py |
| 시간 초과 | 179초 RUNNING, 181초 RUN_TIMEOUT (실행 조회·보고서 조회 둘 다), 목록용 `expire_overdue_runs` | test_run_failures.py |
| 지연 완료 통지 | 시간 초과 뒤 SUCCEEDED → 409, 보고서 저장 안 됨 / FAILED → 200 무시 | test_run_failures.py |
| 중복 완료 통지 | 같은 상태 → 200, 처음 결과 유지 / 다른 상태 → 409 / 추천 문구 중복도 처음 것 유지 | test_run_failures.py |
| 검증 규칙 | 6장 표의 모든 규칙과 fieldErrors 경로, 토큰 401, runId·reviewId 404, 제목 200자 초과 422 | test_completion_validation.py, test_review_flow.py |
| 첨부 | 업로드 201·415·413, 파일 이름 255자 초과 422, 합계 10MB, 남의 파일·없는 파일·이미 쓴 파일 422, 검토 건별 목록·직원 다운로드 권한, Agent에는 빈 배열 전달 | test_attachments.py |
| 시각 형식 | 검토·실행·관리자 API 모두 `+09:00` 초 단위 (테스트 DB를 UTC로 두고 확인), 오프셋 없는 `from`/`to`는 한국시간 | test_times.py |
| 중복 클릭 | 같은 Idempotency-Key → 같은 runId, 작업 요청 1번 / 다른 내용 → 409 | test_review_flow.py |
| 동시 요청 | 다른 세션이 검토 건 행을 잠근 동안 AI 추천 요청·재시도 2개가 잠금을 기다리고, 풀린 뒤 202 하나·409 하나, 실행은 하나만 생김 | test_review_locks.py |
| 인덱스 안전망 | 코드 확인을 거치지 않고 실행 중 실행을 DB에 직접 넣은 뒤 AI 추천 요청·재시도 → 500이 아니라 409, 새 실행·Agent 요청 없음 | test_review_locks.py |
| 잠금 순서 | 완료 통지·실행 조회 중 시간 초과·Agent 작업 요청 실패 처리·[닫기]가 실행 행보다, 법무 [검토 시작]·의견 전송이 법무 요청 행보다 검토 건 행을 먼저 기다림(그동안 뒤의 행은 비어 있음), 목록용 시간 초과는 잠긴 검토 건을 건너뜀 | test_review_locks.py |
| 검토 접수 | 미로그인·비활성 계정 401, 잘못된 제품 분류 422, 저장 중 오류 시 검토 건·첨부 연결·실행·활동 로그·멱등성 키 모두 롤백(Agent 요청 없음, 같은 키로 다시 보내면 정상 접수) | test_review_request.py |
| 정리 명령 | 24시간 지난 중복 방지 키 삭제(지운 키는 새 요청으로 처리), 24시간 지나도록 검토 건에 안 붙은 첨부 삭제(최근 파일·붙은 파일은 남김, 지운 첨부로 요청하면 422), DB에 없는 파일은 1시간 지난 것만 삭제, 폴더 밖 경로 거부, `--dry-run`은 아무것도 지우지 않음 | test_maintenance.py |

### 이전 HTTP 연결 확인 (현재 첨부 정책 변경 전)

실제 서버와 HTTP로 동작하는 가짜 Agent 서버를 따로 띄워서 확인했다. 결과는 다음과 같다.

- AI 심의(부적합 v1) → AI 추천 → 재심의(적합 v2)가 끝까지 동작했다.
- 작업 요청(`httpx`)과 완료 통지가 서버 사이에서 실제로 오갔다.
- Agent가 서명 URL로 첨부 파일을 내려받았다.
- 실제 uvicorn 접속 로그에 첨부 다운로드 주소가 `...&sig=*** HTTP/1.1" 401`처럼 서명이 가려져서 남았다.

### 아직 못 한 것

- **진짜 Agent와의 연동 확인**: Agent 서버가 준비되면 같은 시나리오를 다시 돌린다.

## 9. Agent 담당과 정한 것 (2026-11-27)

| 주제 | 정한 내용 | 반영 |
|---|---|---|
| 첨부 실패 코드 | 일시적 실패 `ATTACHMENT_DOWNLOAD_FAILED`(retryable=true), 파일 자체 문제 `INVALID_INPUT`(retryable=false) | 4장. 백엔드는 받은 값을 그대로 저장 |
| 같은 runId 재수신 | Agent는 다시 실행하지 않는다. 처음·진행 중 202, 이미 끝남 200(현재 상태), 완료 통지를 못 보냈으면 같은 결과를 다시 보냄 | 3장. 백엔드는 202·200을 모두 접수로 처리 |
| 토큰 교체 | 교체하는 동안 이전·새 토큰을 모두 받는다 | 7장 '서비스 토큰 교체'. `AGENT_TOKEN_EXTRA` |
| AI 추천 입력 | 최초 AI 심의 보고서를 `initialReport`로 보낸다 | 3장 |
| 서명 URL 로그 | 백엔드는 접속 로그에서 서명을 가리고, Agent는 `attachmentId`만 남긴다 | 7장 '서명 URL과 로그' |

- 설계서 v5.3 7장 실패 코드 표의 `AGENT_UNAVAILABLE` 설명("202가 아닌 응답")은 이 합의에 맞춰 "202·200이 아닌 응답"으로 고쳤다 (설계서 v5.3 수정본).

## 10. 정리 명령

오래된 중복 방지 키와 남는 첨부 파일을 지운다. 코드: `src/backend/app/maintenance.py`

```
cd src/backend
uv run python -m app.maintenance            # 지운다
uv run python -m app.maintenance --dry-run  # 지우지 않고 지울 개수만 본다
```

| 대상 | 지우는 기준 | 순서 |
|---|---|---|
| 중복 방지 키 (`idempotency_keys`) | 만든 지 24시간이 지남 | 한 번에 삭제 |
| 검토 건에 연결되지 않은 첨부 | 올린 지 24시간이 지나도록 검토 요청에 쓰이지 않음 | 첨부마다 DB 행 삭제 → 커밋 → 파일 삭제. 그 사이 검토 건에 붙었으면 건너뜀 |
| DB에 없는 파일 (첨부 폴더) | `attachments` 행이 없고, 바뀐 지 1시간이 지남 (올리는 중인 파일 보호) | 파일 삭제. 첨부 폴더 밖 경로는 지우지 않음 |

- 배포 서버에서는 하루 한 번 예약 실행한다 (cron·작업 스케줄러).
- 첨부 행을 먼저 지우므로, 그 파일 삭제가 실패해도 같은 실행의 'DB에 없는 파일' 정리에서 다시 지운다.
- 지운 키로 다시 요청하면 새 요청으로 처리된다. 지운 첨부로 검토를 요청하면 422(`attachmentIds[i]` INVALID)라 다시 올리면 된다.
- 기준: 설계서 v5.3 수정본 2장 '보관·삭제', 3장 DB 밖 데이터 정리, 부록 C #42·#43.

## 11. 프론트 조회 응답 계약 (현재 코드 기준)

이 절은 2026-11-30 프론트 질문 답변을 현재 `src/backend/app/reviews/state.py`, `lists.py`, `src/backend/app/legal/router.py`, `src/backend/app/reviews/schemas.py`에 맞춰 정리한 것이다. 당시 답변의 전체 예시와 표현은 아래 원본 전문에 남겼다.

| 조회 | `allowedActions`의 현재 기준 |
|---|---|
| `GET /api/v1/reviews` 목록 | 검토 건 작성자에게만 `base_actions()` 결과; 다른 작성자에게는 `[]` |
| `GET /api/v1/reviews/{reviewId}` 상세 | 작성자에게만 `base_actions()` 결과; 다른 작성자에게는 `[]` |
| `GET /api/v1/legal-submissions` 목록 | 검토 대기이면 `START_LEGAL_REVIEW`, 검토 중이면 배정된 담당자에게 `SEND_OPINION`, 그 외 `[]` |
| `GET /api/v1/legal-submissions/{submissionId}` 상세 | 검토 중인 배정 담당자에게만 `SEND_OPINION`; 검토 대기·다른 담당자·전송 완료는 `[]` |

마케팅 목록과 상세는 같은 상태 계산을 사용하지만, 법무 목록과 상세는 검토 대기 상태의 버튼이 다르다. 따라서 네 API의 `allowedActions`가 항상 같다고 가정하지 않는다. 버튼의 최종 값은 `src/backend/app/reviews/codes.py`의 대문자 상수를 사용한다. `SEND_TO_LEGAL`과 `END`는 삭제된 값이며, 적합 보고서는 법무 요청을 자동 생성한다.

마케팅 검토 상세의 `text`는 처음 제출한 원문, `reviewingText`는 최근 실행이 심의하는 문구다(재심의면 추천 문구 또는 직접 수정한 문구, 그 외는 원문). 재심의 보고서가 나오기 전에는 화면이 `reviewingText`를 보여 준다. `report`는 최신 보고서, `previousReport`는 직전 버전의 **전체 보고서 형식**(`runId`, `stage`, `version`, `reviewedText`, `decision`, `summary`, `improvementNote`, `findings`) 또는 `null`이다. 법무 상세의 `previousReport`는 `version`, `decision`, `reviewedText`만 담는다. `latestRunId`는 최근 실행을 가리키므로 보고서 실행을 찾을 때는 `report.runId` 또는 법무 상세의 `reportRunId`를 사용한다. 마케팅 상세에 실행 오류 객체는 없으며 `GET /api/v1/review-runs/{runId}`에서 `error`를 조회한다.

확인 대기 추천 문구가 있으면 마케팅 상세의 `suggestion`에는 첫 문구의 `text`·`rationale`과 함께 `reason`, `items`, `createdAt`, `runId`가 들어 있다. 이전 문서의 단일 문구 예시만을 전체 응답 형식으로 사용하지 않는다. 심의 차수는 `stage` 이름이 아니라 `report.version`으로 표시한다. `AI_SCREENING`은 첫 심의, `RA_RECHECK`는 재심의, `RA_SUGGEST`는 추천 문구 생성 실행이다. 목록의 `LEGAL_REVIEW`는 법무 단계 표시이며 보고서의 `stage`가 아니다.

`findings[].violationCode`의 화면 이름은 백엔드의 `violationName` 필드로 내려오지 않으며, 프론트가 코드표로 표시한다. 출처는 `sources[]`의 `title`, `reference`, `lawText`, `noticeNo`, `effectiveDate`와 사용 가능한 `documentId`, `chunkId`, `evidenceId`, `sourcePage`, `sourceSpan`, `documentVersion`, `hierarchy`를 사용한다. 참고 사례는 `referenceCases[]`에 담긴다. 선택 텍스트 값이 없으면 `null`이고 과거 저장 보고서의 선택 필드는 키가 없을 수 있으므로 화면에서 둘 다 처리한다.


## 프론트 질문 답변 원본 전문

2026-11-30 당시 답변이다. 위 11절과 다른 부분은 현재 코드 기준을 따른다. 줄 끝 공백만 정리했다. Git 원본 SHA-256: `d1e2047a1cdcbeeee2ccc063cd321f246bbcd63be186f12ff21da91867ba8f92`.

<details>
<summary>백엔드_프론트_질문_답변_보고서응답_20261130.md</summary>

~~~~~markdown
# [검토 흐름 백엔드] 프론트 질문 답변: 보고서 응답·버튼·단계

- 대상: 프론트 담당
- 작성: 검토 흐름·AI 연동 담당
- 기준: 백엔드 main `88dbd8c` (적합 시 법무 자동 전환 #32, 옛 값 정리 #33 포함), API 설계서 v5.5

---

## 1. `allowedActions`는 목록과 상세에 모두 있나요?

**네, 모두 있습니다.** 같은 규칙 함수로 계산해서 목록과 상세의 값이 같습니다.

| API | 필드 |
|---|---|
| `GET /reviews` (마케팅 검토함 목록) | 행마다 `allowedActions` |
| `GET /reviews/{reviewId}` (보고서 상세) | `allowedActions` |
| `GET /legal-submissions` (법무 검토함 목록) | 행마다 `allowedActions` |
| `GET /legal-submissions/{submissionId}` (법무 상세) | `allowedActions` |

작성자가 아니면 항상 `[]`입니다. 다른 마케팅 담당자는 보기만 합니다.

## 2. 액션 값은 대문자 상수가 최종인가요?

**네, 대문자 상수가 최종입니다.** 화면 이름은 프론트에서 붙여 주세요.

| 값 | 화면 버튼 |
|---|---|
| `RUN_RA` | [AI 추천 요청] |
| `RETRY_RUN` | [다시 검토] |
| `RECHECK_SUGGESTION` | **[재작성]** (예전 이름 [재심의]) |
| `DISMISS_SUGGESTION` | [닫기] |
| `PUBLISH` | [게시 및 완료] |
| `CANCEL` | [심의 취소] |
| `START_LEGAL_REVIEW` | 법무 [검토 시작] |
| `SEND_OPINION` | 법무 검토 의견 [전송] |
| ~~`SEND_TO_LEGAL`~~, ~~`END`~~ | **삭제됨.** 적합이면 법무 검토 요청이 자동으로 생겨서 버튼이 없습니다 |

## 3. `GET /reviews/{reviewId}` 전체 응답 예시

아래는 부적합 v1 보고서가 있고, 추천 문구가 확인 대기인 경우입니다.

```json
{
  "reviewId": "revw_001",
  "title": "면역력 홍삼 스틱",
  "productCategory": "GENERAL_FOOD",
  "channel": "DETAIL_PAGE",
  "mainIngredients": ["홍삼", "비타민C"],
  "recognitionNo": null,
  "netWeight": "400g",
  "shelfLife": null,
  "text": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
  "reviewingText": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
  "author": {"userId": "usr_002", "name": "마케팅 담당자"},
  "createdAt": "2026-11-30T10:12:03+09:00",
  "runStatus": "SUCCEEDED",
  "latestRunId": "run_002",
  "report": {
    "runId": "run_001", "stage": "AI_SCREENING", "version": 1,
    "reviewedText": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
    "decision": "UNSUITABLE",
    "summary": "일반식품에 기능성 표현이 있습니다.",
    "improvementNote": "기능성 표현을 빼 주세요.",
    "findings": [{
      "sentenceId": "s1", "text": "하루 한 포로 면역력 개선에 도움을 줄 수 있습니다.",
      "decision": "UNSUITABLE", "rationale": "일반식품은 기능성을 표시할 수 없습니다.",
      "violationCode": "3",
      "sources": [{"title": "식품 등의 표시·광고에 관한 법률", "reference": "제8조 제1항", "url": null,
                   "lawText": "누구든지 ...", "noticeNo": null, "effectiveDate": null}],
      "referenceCases": [{"title": "일반식품 면역 기능성 표방 광고", "summary": "시정명령",
                          "caseRef": null, "caseDate": null, "url": null}],
      "alternativeText": "맛과 원료 중심으로 표현해 보세요."
    }]
  },
  "previousReport": null,
  "suggestion": {"runId": "run_002", "text": "하루 한 포, 맛있게 즐기는 건강한 습관.",
                 "rationale": "기능성 표현을 빼고 섭취 습관 중심으로 바꿨습니다.",
                 "createdAt": "2026-11-30T10:14:40+09:00"},
  "legal": null,
  "closeType": null,
  "closedAt": null,
  "allowedActions": ["RECHECK_SUGGESTION", "DISMISS_SUGGESTION"]
}
```

- **`latestRunId`**: 가장 최근 실행입니다. 진행 중이거나 실패한 실행, 추천 문구 생성 실행도 포함합니다. 보고서를 가리킬 때는 `report.runId`를 씁니다.
- **`suggestion`**: 확인 대기인 추천 문구가 있을 때만 값이 있고, 없으면 `null`입니다.
- **`previousReport`**: v2 이상일 때 `{version, decision, reviewedText}`이고, v1이면 `null`입니다.
- **`legal`**: 법무 요청이 있으면 `{submissionId, legalStatus, reviewer, sentAt, decidedAt, reason}`이고, 없으면 `null`입니다.
- ⚠️ **`error`는 상세 응답에 없습니다.** `runStatus`가 `FAILED`이면 `GET /review-runs/{latestRunId}`를 불러야 합니다. 그 응답의 `error`가 `{code, message, retryable}`입니다.

## 4. 백엔드 stage와 화면 단계 매핑

"n차"는 stage가 아니라 **`report.version`**으로 표시해 주세요. 설계서에 "화면의 'n차 심의'는 버전 번호와 같다"고 되어 있고, 재심의는 여러 번 반복될 수 있어서(v2, v3, …) "2차"로 고정하면 맞지 않습니다.

| stage | 화면 |
|---|---|
| `AI_SCREENING` | 1차 심의 (`version` = 1) |
| `RA_RECHECK` | 재심의, `version`차 심의 (2 이상) |
| `RA_SUGGEST` | AI 추천 문구 생성 중 또는 확인 대기 (보고서 없음) |
| `LEGAL_REVIEW` (목록의 `stage`에만 있음) | 법무 검토 |

## 5. `violationName`을 실제 응답에 넣나요?

**지금은 없습니다.** 설계서 6장 화면 항목 표에 "위반 유형: `violationCode` (이름은 부록 D)"라고 되어 있어서, 현재 기준은 프론트가 부록 D 표로 이름을 붙이는 것입니다. 백엔드에서 내려주는 게 낫다면 추가할 수 있으니, 원하시는지 알려 주세요.

## 6. `alternativeText`가 없으면 항상 `null`인가요?

**네, 항상 `null`입니다.** 키는 늘 있고, 값은 빈 문자열이 아닌 문장이거나 `null`입니다. 완료 통지에 빈 문자열이 오면 422로 거절하고, 키가 빠져 있으면 `null`로 저장합니다.

같은 규칙이 적용되는 필드: `improvementNote`, 출처의 `url`·`lawText`·`noticeNo`·`effectiveDate`, 사례의 `caseRef`·`caseDate`·`url`.

(12-01 추가) 출처의 원문 추적 필드 `documentId`·`chunkId`·`evidenceId`·`sourcePage`(정수)·`sourceSpan`·`documentVersion`도 같은 규칙입니다. 다만 이 필드가 생기기 전에 저장된 보고서에는 키 자체가 없으니, 키가 없을 때와 `null`일 때를 똑같이 처리해 주세요.

## 7. `sources`·`referenceCases`의 상세 필드를 화면에서 보여 줘야 하나요?

**설계서 기준으로는 보여 줘야 합니다.** 설계서 6장 화면 항목 표 기준입니다.

| 화면 항목 | 필드 |
|---|---|
| 근거 법령·조항 문구 원문 | `sources[]`의 `title`, `reference`, `lawText` |
| 고시 버전·시행일 (시행 전이면 표시) | `sources[].noticeNo`, `.effectiveDate` |
| 원문 위치 (값이 있을 때만, 12-01 추가) | `sources[].sourcePage`, `.sourceSpan`, `.documentVersion` |
| 참고 사례 | `referenceCases[]` |

펼치기 여부는 화면에서 정하면 됩니다. 추천은 `title`과 `reference`는 바로 보이게 하고, `lawText`와 사례 상세는 펼쳐 보기로 두는 방식입니다. 값이 `null`인 필드는 숨겨 주세요.

---

참고: 법무 자동 전환과 함께 아래 값이 삭제되었습니다(#33). 설계서 v5.5에도 반영되어 있습니다.

| 삭제된 것 | 지금 보내면 |
|---|---|
| `POST /reviews/{reviewId}/legal-submissions` (수동 법무 요청) | 404 |
| `closeType=ENDED` ([요청 안 함]) | 422 `VALIDATION_ERROR` |
| 목록 필터 `legalStatus=NOT_SENT`, `result=ENDED`, `action=SEND_TO_LEGAL`·`END` | 400 `INVALID_QUERY` |
| 대시보드 할 일 카드 `tasks.sendToLegal` | 응답에 없음 |

법무 요청이 없는 건의 `legal`과 목록의 `legalStatus`는 `null`입니다.
~~~~~

</details>
