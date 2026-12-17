# 식품 광고 심의 후속조치 및 게시 검증 AI 에이전트

식품 광고 검토에 필요한 법령·사례·제품 자료를 원문 출처와 함께 찾고, 검토 결과와 후속 업무에 연결하는 프로젝트입니다.

마케팅 담당자가 광고 문구를 접수하면 AI가 관련 근거 후보와 검토 보고서를 만들고, 담당자가 수정·재검토와 법무 검토를 이어갈 수 있도록 돕습니다. **AI 결과는 검토 자료이며 최종 판단은 담당자가 합니다.** 이 저장소는 개발 중이므로 화면 시연과 실제 판정에 필요한 실행 조건을 구분해 안내합니다.

## 목차

- [프로젝트 배경](#시장과-문제)
- [주요 기능과 현재 상태](#주요-기능과-현재-상태)
- [빠르게 화면 보기](#빠르게-화면-보기)
- [프로젝트 구성](#프로젝트-구성)
- [전체 로컬 실행](#로컬-실행-순서)
- [실제 사용 흐름](#실제-시연-순서)
- [검색 방식과 검증 결과](#핵심-흐름)
- [팀과 라이선스](#팀과-라이선스)

## 시장과 문제

**일반식품 온라인 부당광고 적발 건수**가 2022년 8,813건, 2025년 14,254건으로 늘어났습니다. 수치의 출처와 기획 배경은 [팀 기획보고서](<docs/기획/[기획설계] MLE_3팀_기획보고서_v2.0.md>)를 참고하세요.

이를 막기 위해 마케팅 담당자와 법무 담당자는 해당 광고 문구가 위법인지 아닌지 일일이 확인해야 합니다. 하지만 광고 문구의 법령 적용 여부를 마케팅 담당자가 바로 확인하기 어렵고, 법무 담당자는 요청마다 법령·사례를 다시 찾아야 한다는 점입니다. 수정·재검토 과정과 반려 사유 전달이 메일·메신저에 흩어지면 진행 상태와 이력을 함께 확인하기 어렵다는 문제를 해결하고자 **식품 광고 심의 후속조치 및 게시 검증 AI 서비스**를 개발하게 되었습니다.

| 페르소나 | 현재 업무에서 겪는 어려움 | 필요한 지원 |
|---|---|---|
| 마케터(마케팅 담당자) | 광고 문구가 관련 규정에 맞는지 스스로 확인하기 어렵고, 반려 후 수정 문구를 다시 작성·요청해야 함 | 제품 정보와 문구를 입력해 관련 근거 후보를 확인하고, 수정안·재검토 결과·이전 이력을 한 건에서 조회 |
| 심의 담당자(사전 검토·품질/규제 담당) | 표현, 제품 분류, 인정 범위, 법령·사례를 함께 대조해야 하며 적용 시점이 다른 자료를 구분해야 함 | 문구별 의심 표현과 원문 출처, 조항·사례의 연결 경로, 시행일 및 미확인 항목을 확인해 사람 검토에 활용 |
| 법무 담당자 | 요청 건마다 근거를 다시 찾고, 검토 의견과 후속 처리 상태를 별도로 추적해야 함 | 원문 근거가 붙은 보고서를 검토하고 의견을 남기며, 요청·의견·후속 처리 이력을 조회 |

## 주요 기능과 현재 상태

| 기능 | 현재 상태 | 사용 조건 |
|---|---|---|
| 광고 입력·검토함·보고서 화면 | fixture와 API 모드 제공 | fixture는 백엔드 없이 실행 가능 |
| 로그인·검토 접수·상태 조회·법무 검토 | 프런트엔드와 백엔드 API 연결 | 백엔드와 PostgreSQL 필요 |
| AI 판정·추천 문구·재검토 | Agent 접수 서버와 워커로 처리 | 검색 데이터·색인·모델 접속 필요 |
| 임시 저장 | API 모드에서 아직 연결되지 않음 | 프런트엔드의 `saveDraft`는 `not-configured` 반환 |

화면과 API의 자세한 범위는 [프런트엔드 README](src/frontend/README.md)와 [백엔드 README](src/backend/README.md)를 참고하세요. 법령·사례 검색 결과는 **근거 후보**이며, 자료의 시행일이나 제품 적용성이 확인되지 않으면 담당자가 원문을 확인해야 합니다.

## 빠르게 화면 보기

백엔드 없이 화면 흐름을 살펴보려면 저장소 루트에서 `.env.example`을 `.env`로 복사하고 `VITE_USE_FIXTURES=true`를 설정합니다. 그다음 `src/frontend`에서 실행합니다.

```powershell
cd src/frontend
npm.cmd install
npm.cmd run dev
```

브라우저에서 `http://localhost:5173`을 엽니다. fixture 결과는 시연용 데이터입니다. 실제 API와 AI 판정을 확인하려면 아래 [로컬 실행 순서](#로컬-실행-순서)에 따라 백엔드·Agent·검색 환경을 준비하고 `VITE_USE_FIXTURES=false`, `VITE_API_BASE_URL=http://localhost:8000/api/v1`로 설정합니다.

## 프로젝트 구성

| 구성 요소 | 역할 | 상세 문서 |
|---|---|---|
| React·TypeScript 프런트엔드 | 광고 입력, 진행 상태, 보고서, 검토함 | [프런트엔드 README](src/frontend/README.md) |
| FastAPI·PostgreSQL 백엔드 | 계정·권한, 검토 요청·이력, 법무 검토 API | [백엔드 README](src/backend/README.md) |
| Agent·검색·Neo4j | 근거 검색, 판정·추천 작업, 원문 출처 추적 | [Agent 연동](docs/백엔드/백엔드_검토흐름_Agent연동.md), [근거 검색 전략](docs/검색/근거검색_전략.md) |

팀원이 Vercel 화면과 공개 백엔드를 사용·운영할 때는 [Vercel·공개 백엔드 배포 운영 매뉴얼](docs/운영/Vercel_공개백엔드_배포_운영_매뉴얼.md)을 참고하세요.

그래프 스키마와 평가셋의 DB 기준은 [Neo4j 그래프 스키마·평가 기준 v2.1](docs/지식그래프/Neo4j_그래프_스키마_설계서v2.1.md)을 참고하세요. 로컬 `kgeval` 측정값과 팀 Aura 적재값은 서로 다른 범위입니다.

공식 `VectorCypherRetriever` + 기존 BM25 검색과 화면의 근거 탐색 경로는 [전환·운영·검증 가이드](docs/검색/GraphRAG_검색_전환_및_근거경로_2026-12-11.md)를 참고하세요. 같은 Dense 색인을 Neo4j에 적재한 뒤 큐 워커에서 `--retriever neo4j_fused`로 선택합니다.

문서·조·항·호·목의 소속 계층과 실제 탐색 관계의 출발·도착 ID·방향은 [계층·경로 데이터 계약](docs/검색/근거_소속계층_탐색경로_계약_2026-12-11.md)에 설명되어 있습니다. 두 정보는 화면에서 구분해 표시합니다.

검색·그래프 후보의 탈락 단계·사유 코드·순위·점수 기록과 화면 전달 범위는 [탈락 후보 기록 계약](docs/검색/탈락후보_감사기록_계약_2026-12-11.md)을 참고하세요.

## 로컬 실행 순서

이 절은 **최초 환경 구축 순서**입니다. 촬영할 때의 화면·업무 순서는 아래 [실제 시연 순서](#실제-시연-순서)를 따릅니다. 아래 명령은 별도 표시가 없으면 **저장소 루트**에서 실행합니다. Python 3.12 이상과 `uv`, Node.js와 npm, PostgreSQL 17, 로컬 Neo4j가 필요합니다. Dense 검색에는 KURE-v1 모델과 원문 청크가 필요하고, 실제 심의에는 OpenAI 호환 판정 모델이 필요합니다. 백엔드 DB와 Agent DB는 별도로 만듭니다.

1. **데이터와 환경 변수 준비.** `data/data_chunking/text_chunks.jsonl`, `data/document_registry.csv`, `data/document_status.csv`를 같은 릴리스로 준비합니다. 원문 청크와 생성 색인은 Git에 포함되지 않을 수 있습니다. 루트의 `.env.example`을 `.env`로 복사하고 `DATABASE_URL`, `AGENT_DATABASE_URL`, `AGENT_TOKEN`, `AGENT_URL`, `NEO4J_LOCAL_*`, `AGENT_MODEL_BASE_URL`, `AGENT_MODEL_NAME`을 로컬 환경에 맞게 채웁니다. 백엔드와 Agent는 같은 `AGENT_TOKEN`을 사용합니다. 판정 모델에 인증이 필요하면 `AGENT_MODEL_API_KEY`도 설정합니다. 자세한 DB 설정은 [백엔드 README](src/backend/README.md)를 참고하세요.
2. **검색 색인 준비.** 고정 revision의 `nlpai-lab/KURE-v1`을 로컬 Hugging Face 캐시에 준비한 뒤 아래 명령을 실행합니다. 스모크 실행은 전체 작업 시간을 추정합니다. 전체 실행이 10분을 넘는 경우 소요 시간과 실행 환경을 확인한 뒤 `--allow-long-run`을 붙입니다. 색인은 `tmp/retrieval/dense/<index_version>/`에 저장되며, 이후 워커에서 그 버전을 지정할 수 있습니다.

   ```powershell
   uv sync
   uv run python scripts/build_dense_index.py --smoke 500
   uv run python scripts/build_dense_index.py --full
   # 10분 초과가 확인된 경우: uv run python scripts/build_dense_index.py --full --allow-long-run
   uv run python -m src.supervisor.build_annex1_code_map
   ```

   `.env`에서 `DENSE_VECTOR_BACKEND=pgvector`를 쓴다면 [Agent DB에 pgvector 확장과 벡터 표를 준비](docs/운영/공유DB_GCP_VM_pgvector.md)하고, **워커가 사용할 동일한 색인 버전**을 적재합니다. `--dry-run`은 로컬 파일만 검사하며 DB 적재 여부는 확인하지 않습니다. 버전이 이미 적재돼 있으면 실제 명령은 건너뜁니다. 새 색인을 만들었다면 새 버전도 적재해야 합니다. [pgvector 연결·검증 결과](docs/운영/pgvector_연결_검증결과_2026-12-07.md)를 참고하세요.

   ```powershell
   uv run python scripts/load_pgvector_index.py --index-dir 'tmp/retrieval/dense/<index_version>' --dry-run
   uv run python scripts/load_pgvector_index.py --index-dir 'tmp/retrieval/dense/<index_version>'
   ```

3. **Neo4j 그래프 준비.** 로컬 `kgeval` DB를 만들고 `.env`의 `NEO4J_LOCAL_URI`, `NEO4J_LOCAL_USER`, `NEO4J_LOCAL_PASSWORD`를 설정합니다. 검색기의 그래프 확장 기본 DB도 `kgeval`입니다. `SEARCH_GRAPH_NEO4J_*`가 설정돼 있으면 검색기는 그 주소·인증·DB를 우선 사용하므로, 로컬 그래프 시연 전 대상이 맞는지 확인합니다. [광고 심의 핵심 범위 적재 절차](docs/지식그래프/전수_적재_로더.md#광고-심의-핵심-범위-적재-2026-12-03)에 따라 추출 결과 `legal.jsonl`, `structured.jsonl`, `llm.jsonl`을 생성한 다음, 범위와 `invalid_records=0`을 확인하고 적재합니다. 추출의 LLM 경로에는 `OPENAI_API_KEY`가 필요합니다. 이미 같은 청크 릴리스로 만든 추출 결과가 있다면 재사용할 수 있습니다.

   ```powershell
   uv run python -m src.graph_loading.extraction_loader --input output/extraction_core/legal.jsonl output/extraction_core/structured.jsonl output/extraction_core/llm.jsonl --dry-run --evidence text --entity-exclusions docs/evidence/orphan_decision_worklist_second_pass_2026-12-14.csv docs/evidence/cq_review_exclusions_2026-12-14.csv
   uv run python -m scripts.graph_load_snapshot snapshot --database kgeval --output output/kgeval_before.json
   uv run python -m scripts.migrate_violation_type_unique --target local --database kgeval --dry-run
   uv run python -m scripts.migrate_violation_type_unique --target local --database kgeval
   uv run python scripts/load_violation_type_seed_to_neo4j.py --target local --database kgeval
   uv run python -m src.graph_loading.extraction_loader --input output/extraction_core/legal.jsonl output/extraction_core/structured.jsonl output/extraction_core/llm.jsonl --target local --database kgeval --evidence text --entity-exclusions docs/evidence/orphan_decision_worklist_second_pass_2026-12-14.csv docs/evidence/cq_review_exclusions_2026-12-14.csv
   uv run python -m scripts.graph_load_snapshot snapshot --database kgeval --output output/kgeval_after.json
   ```

   기존 DB에서는 `ViolationType(code, rule_version)` 일반 인덱스와 로더의 유일성 제약이 충돌할 수 있어 마이그레이션이 필요합니다. dry-run에서 예상된 `skipped` 사유를 확인하고 적재 후 노드·관계 수, 중복 키, 출처 불일치를 전후 스냅샷으로 대조하세요. `graph_load_snapshot compare`는 짝 조항 **32쌍**(2026-12-11 확정한 위반 유형 기준표 기준)을 고정 기대값으로 검사합니다. 기준표를 넣기 전이거나 이전 기준표(26쌍)를 쓰는 DB는 실패로 표시되므로, 위반 유형 시드를 먼저 적재하세요. 이전 스냅샷을 비교할 때는 `--expected-pairs 26`을 붙입니다.

4. **백엔드와 Agent 접수 서버 실행.** PostgreSQL에 백엔드용 `adguard`와 Agent 전용 `adguard_agent` DB를 만들고, 서로 다른 접속 주소를 `.env`에 설정합니다. 아래 서버 명령은 각각 별도 터미널에서 계속 실행합니다. Agent 접수 서버는 작업을 DB에 저장하며, 테이블은 처음 실행할 때 생성됩니다.

   ```powershell
   cd src/backend
   uv run alembic upgrade head
   uv run uvicorn app.main:app --reload
   ```

   ```powershell
   # 새 터미널, 저장소 루트
   uv run uvicorn src.supervisor.main:create_app_from_env --factory --host 127.0.0.1 --port 9000 --env-file .env
   ```

5. **Agent 워커 실행.** 백엔드에서 검토를 요청하면 접수 서버가 Agent DB에 작업을 저장합니다. 실제 화면 시연 전 아래 큐 워커를 별도 터미널에서 실행해 둡니다. 워커는 대기 작업과 미전송 완료 통지를 순서대로 찾아 처리하며, 실패하면 종료하므로 원인을 해결한 뒤 다시 실행합니다. `--index-version`을 생략하면 완성된 전체 색인 중 최신 버전을 선택합니다. 모델 API 인증과 검색 색인·원문 청크가 준비되어 있어야 실제 판정이 가능합니다. 워커는 검색 모델을 한 번만 불러와 계속 쓰므로(메모리 약 1.6GB) 코드나 검색 색인을 바꾸면 다시 켭니다.

   ```powershell
   uv run python -m src.supervisor.queue_worker --search live --index-version '실제-색인-버전'
   ```

   한 건을 직접 처리하거나 완료 통지를 재전송할 때는 `uv run python -m src.supervisor.review_worker '실제-runId' --index-version '실제-색인-버전'`를 사용합니다. 큐 워커를 한 건만 점검할 때는 `--once`를 붙입니다.

6. **화면 실행.** `src/frontend`에서 `npm.cmd install` 후 `npm.cmd run dev`를 실행합니다. 실제 API 대신 화면 흐름만 확인할 때는 루트 `.env`에서 `VITE_USE_FIXTURES=true`로 설정합니다. API 연동 모드는 [프런트엔드 README](src/frontend/README.md)를 참고하세요. 백엔드 API 문서는 `http://localhost:8000/docs`, Vite 기본 화면은 `http://localhost:5173`입니다.

Agent 접수·워커의 요청 형식과 고정 근거 시연은 [백엔드·Agent 연동 문서](docs/백엔드/백엔드_검토흐름_Agent연동.md#agent-접수-서비스-실행)에 있습니다. 검색 방식과 그래프 확장 조건은 [근거 검색 전략](docs/검색/근거검색_전략.md)을 참고하세요.

## 실제 시연 순서

실제 API를 보여줄 때는 루트 `.env`의 `VITE_USE_FIXTURES=false`, `VITE_API_BASE_URL`을 확인합니다. fixture 화면은 백엔드 없이 흐름을 보여주는 별도 모드이므로 영상에서 실제 판정 결과와 구분해 표시합니다. 촬영 전에 백엔드·Agent 접수 서버·큐 워커·프런트 화면을 모두 켜고, 사용할 색인 버전과 모델 접속을 확인합니다. 개발용 계정이 필요하면 [백엔드 계정 만들기](src/backend/README.md#계정-만들기)를 따릅니다.

1. 마케팅 계정으로 로그인해 `/checks/new`에서 제품 분류, 채널, 원료, 광고 문구를 입력합니다. 벌꿀 예시와 입력값은 [PoC 시연 시나리오](<docs/기획/PoC_시연_시나리오 v1.0.md>#5-시연-입력)를 참고합니다.
2. 심의를 요청하고 실행 상태(`QUEUED → RUNNING → SUCCEEDED`)와 보고서의 판정·법령 출처·참고 사례를 확인합니다.
3. 부적합이면 수정 문구 추천, 담당자 문구 선택·수정, 재검토를 차례로 보여줍니다. 재검토가 적합일 때만 자동 법무 검토 대기와 법무 계정의 검토함을 보여줍니다.
4. 보고서와 검토 이력을 확인합니다. 녹화에 사용한 실제 판정·위반 코드·재검토 결과를 먼저 확인하고, 시나리오 문서의 **기대 결과**와 다르면 실제 결과를 설명합니다.

검색·모델만 사전 점검할 때는 `uv run python scripts/check_agent_model.py --live --title '천연벌꿀 인터넷 광고' --text '면역력 강화, 피로회복' --index-version '실제-색인-버전'`을 사용할 수 있습니다. 이 명령은 백엔드 접수·보고서 저장을 거치지 않으므로 전체 화면 시연의 성공 증빙으로 취급하지 않습니다.

## 경쟁 방식 비교

> 아래 표는 특정 제품의 기능·성능을 실측 비교한 결과가 아니라, 기획보고서의 업무 시나리오를 기준으로 한 **일반적인 사용 방식 비교**입니다. 개별 챗봇이나 검색 서비스의 기능은 제품·설정에 따라 다를 수 있습니다.

| 비교 기준 | 일반 LLM 챗봇 단독 사용 | 법령 검색 서비스 단독 사용 | 수기 심의 | 이 프로젝트의 지향점 |
|---|---|---|---|---|
| 근거와 출처 | 답변의 인용을 사용자가 원문과 대조해야 함 | 원문 조항 조회 가능, 광고 문구와의 연결은 사용자가 검토 | 담당자가 출처를 모아 기록 | 법령·사례·제품 자료의 **원문 경로가 있는 근거 후보** 제공 |
| 시행일·적용 시점 | 답변에 사용된 법령 버전과 시행일을 별도 확인 | 버전·시행일을 조회해 광고 시점과 대조 | 담당자가 직접 대조 | 확보한 시행일을 표시하고 미확인 시 이를 드러내며 적용 가능성 검토에 전달 |
| 결과의 성격 | 생성된 설명을 검토 자료로 활용 | 검색된 조항을 검토 자료로 활용 | 담당자가 판단 | 검색 결과를 **판정이 아닌 근거 후보**로 제시하고 최종 판단은 담당자가 수행 |
| 후속 업무 | 요청·의견·상태 관리는 별도 도구에 의존 | 요청·의견·상태 관리는 별도 도구에 의존 | 메일·메신저·문서 등으로 관리 | 보고서, 재검토, 법무 의견, 처리 이력을 같은 업무 흐름에 연결 |

**검증 범위:** [그래프 품질 검증 보고서](docs/지식그래프/지식추출_그래프_품질검증_보고서_v0.1.md)의 측정용 그래프
> 도메인 관계 21,776개와 노드 22,143개의 원문 청크 추적률은 각각 **100%**였습니다. 이는 전체 서비스의 모든 응답이 항상 정확한 출처를 제시한다는 뜻은 아닙니다. 같은 보고서에서 법령 청크의 시행일 보유율은 **92.59%**로 기록되어 있으므로, 시행일 미확인 자료를 자동으로 적용 가능하다고 취급하지 않습니다.

## 핵심 흐름

- **지식 추출:** 원자료를 작은 단위(청크)로 나눈 뒤, 자료 형태에 맞는 규칙이나 언어 모델로 개체·관계를 추출하고 출처와 함께 그래프에 적재합니다. [파이프라인·시각화 보기](docs/지식그래프/지식추출_파이프라인.md)
- **근거 검색:** 광고 문장과 제품 정보를 기준으로 법령·사례·제품 사실을 찾습니다. 키워드·의미 검색 결과를 합치고 날짜·제품 적용성을 반영해 원문 근거 후보를 반환합니다. [검색 전략·시각화 보기](docs/검색/근거검색_전략.md)

## 하이브리드 검색 비교: 벌꿀 광고 1건

PoC 시연 문구 `면역력 강화, 피로회복`을 BM25(키워드), Dense(의미), Fused(BM25+Dense 순위 융합)로 각각 검색했습니다. 각 방식에서 **법령 파생 질의만 끄거나 켜고**, 검색 뒤에는 동일한 로컬 Neo4j 짝 조항 그래프 확장을 적용했습니다. 법령 검색 전략 `guarded_v8`, 일반식품 분류, 기준일 `2026-04-14`(`IN_FORCE`), 법령 상위 5건, 23,625개 청크의 동일 색인·메타데이터를 고정했습니다.

| 검색 방식 | 파생 질의 | 정답 별표 행 검색 순위 | 기대 법률 조항 직접 검색 | 그래프 확장 후 기대 조항 | 위반 코드 3 근거 |
|---|---|---:|---|---|---|
| BM25 | 끔 | 5위 밖 | 상위 5건 밖 | 없음 | 없음 |
| BM25 | 켬 | 1위 | 상위 5건 밖 | 추가됨 | 있음 |
| Dense | 끔 | 5위 밖 | 상위 5건 밖 | 없음 | 없음 |
| Dense | 켬 | 1위 | 상위 5건 밖 | 추가됨 | 있음 |
| Fused | 끔 | 5위 밖 | 상위 5건 밖 | 없음 | 없음 |
| Fused | 켬 | 1위 | 상위 5건 밖 | 추가됨 | 있음 |

정답 별표 행은 시행령 별표 1의 `R012`, 기대 법률 조항은 법 제8조제1항제3호입니다. 이 문구에서는 파생 질의를 켰을 때 세 방식 모두 별표 행을 1위로 찾았고, 그래프가 연결된 법률 조항을 **검색 상위 5건 뒤에 추가**했습니다. 따라서 그래프가 추가한 조항을 직접 검색의 Hit@5 성공으로 세지 않습니다. 파생 질의를 끈 Dense·Fused도 그래프 근거를 하나 추가했지만, 기대 조항이 아닌 제8조제1항제1호였습니다.

이 표는 **광고 문구 한 건의 실행 경로 비교**이며, 전체 검색 정확도나 속도 우열을 나타내지 않습니다. 시연용 고정 근거에 담긴 특정 처분 사례도 실제 검색의 참고 사례 상위 3건에는 없었습니다. 실행 조건, 근거 ID, 여섯 결과는 [비교 보고서](docs/experiments/벌꿀광고_검색전략_6가지비교_2026-12-04.md#2-파생-질의-확장-전후-비교)와 [원자료 JSON](docs/experiments/honey_query_expansion_six_way_20261204.json)에서 확인할 수 있습니다.

## 테스트와 참고 자료

프런트엔드는 `src/frontend`에서 `npm.cmd test -- --run`, `npm.cmd run typecheck`, `npm.cmd run build`로 확인할 수 있습니다. 백엔드는 `src/backend`에서 `uv run pytest tests`를 실행하며 별도의 테스트 DB가 필요합니다. 실행 조건과 추가 검증 명령은 각 구성 요소의 README를 참고하세요.

검색·그래프의 수치와 시연 결과는 측정 시점의 데이터·색인·설정에 따른 결과입니다. 최신 평가·운영 기록은 [그래프 품질 검증 보고서](docs/지식그래프/지식추출_그래프_품질검증_보고서_v0.1.md), [검색 전략](docs/검색/근거검색_전략.md), [시연 시나리오](<docs/기획/PoC_시연_시나리오 v1.0.md>)에서 확인할 수 있습니다.

## 팀과 라이선스

MLE 3팀의 담당 분야는 [기획보고서의 역할 분담](<docs/기획/[기획설계] MLE_3팀_기획보고서_v2.0.md>)을 기준으로 정리했습니다.

| 팀원 | 주요 담당 분야 |
|---|---|
| 김수민 | AI·Agent, 모델, 검색, 배포·인프라 |
| 김유건 | 데이터, 지식그래프, 평가·검증 |
| 홍기표 | 백엔드, Agent, 모델 |
| 엄가현 | 백엔드, 검색, 배포·인프라, 프런트엔드 |
| 김동석 | 프런트엔드, 평가·검증 |

현재 저장소에는 라이선스 파일이 없습니다. 재사용·배포 조건은 라이선스가 정해진 뒤 이 절에 반영합니다.
