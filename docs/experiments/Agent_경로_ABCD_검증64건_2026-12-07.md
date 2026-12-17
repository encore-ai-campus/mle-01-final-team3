# Agent 경로 A/B/C/D 평가 (Validation 64, Qwen2.5-7B Base, 2026-12-07)

## 1. 목적과 실행 구분

PR #139는 판정 모델을 직접 호출한 결과입니다. 이 문서는 같은 64건을 **운영 Agent 코드 경로**(`evaluate_with_search` → `judge_with_http` → 가드레일)로 다시 평가했습니다. 모델, 가중치, 추론 설정, 응답 스키마 v3, 지표와 분모는 바꾸지 않았습니다. 신규 파인튜닝, 학습·평가 데이터 변경, Protected Test 사용은 없습니다.

| 구분 | 최초 검색 | 보완 검색(R3b) | 판정 호출 | 용도 |
| --- | --- | --- | --- | --- |
| 모델 직접 호출 (PR #139) | 스냅샷 | 스냅샷 | 평가 스크립트 | 기존 기준값 |
| Stage 1 Agent 고정 Replay | 스냅샷 | 스냅샷 | Agent | 직접 호출과 같은 근거로 Agent 경로 입력·출력 확인 |
| Stage 2 Agent 동적 보완 | 스냅샷 | Supervisor가 R3b를 판단하고 `annex_items` 실제 호출 | Agent | 실제 보완 검색 동작 확인 |
| Stage 3 완전 live | 실제 검색 | 실제 `annex_items` | Agent | 소량 End-to-End (8건). 고정 Replay와 별개 |
| 통합 테스트 | 실제 검색 | - | Agent 워커 | 백엔드 → Supervisor → 검색 → RunPod → 백엔드 |

조건: A 기본 프롬프트, B CoT 프롬프트, C 기본 + R3b 보완 검색(표본당 최대 1회), D CoT + R3b.

## 2. 구현 (브랜치 `exp/agent-abcd`, 기본 동작 불변)

- `src/supervisor/experiment_options.py`: 프롬프트 선택(`baseline`/`cot`), R3b 판단, 보완 검색 병합(최초 근거와 순서 보존, 중복 제거, 정답 라벨 입력 없음, 실패 시 최초 근거로 계속).
- `fixed_review.judge_with_http`(`prompt_variant`), `retrieval_evidence.evaluate_with_search`(`supplement`), `review_worker`(`--prompt-variant`, `--supplement`). 옵션을 주지 않으면 기존과 같습니다.
- `scripts/run_agent_abcd.py`(실행기), `scripts/analyze_agent_vs_direct.py`(입력·판정 비교), `scripts/agent_run_evidence.py`(호출 증빙). 채점은 PR #139와 같은 `cp08_metrics`/`run_conditions`에 Agent가 보낸 요청·응답을 넘겨 수행했습니다.
- 테스트: `tests/test_agent_experiment_options.py` 9건, `tests/test_run_agent_abcd.py` 6건 통과. 기존 테스트의 실패 14건(워크트리에 `data_chunking` 없음)은 변경 전후 같습니다.

## 3. 실행 환경과 실제 모델 호출 증빙

- 모델 서버: RunPod vLLM 0.11.0, SSH 터널 `http://127.0.0.1:18000/v1`. alias `qwen25-base`, revision `a09a35458c702b33eeacc393d103063234e8bc28`, 어댑터 없음, 최대 컨텍스트 8192. 서버 `/v1/models`로 확인했습니다. 추론 설정은 temperature 0, max_tokens 512입니다.
- Stage 1: Agent HTTP 호출 256회, 전부 200, 서버 발급 `chatcmpl-` id 256개 모두 서로 다름(Mock 아님). 모델 추론 평균 5.98초, P95 7.99초, 입력 토큰 합 616,566, 출력 토큰 합 55,110. Agent 상태 256건 모두 SUCCEEDED, Agent와 채점기의 가드레일 판정 불일치 0건.
- 검색 환경(Stage 2·3): guarded_v8, 그래프 확장 사용, `DENSE_VECTOR_BACKEND=pgvector`, Neo4j DB `9ce17d97`(조회만), 임베딩 `nlpai-lab/KURE-v1`, 색인 `dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549`. 서비스 초기화 25~106초.
- 증빙 원본: `tmp/agent_abcd/` 아래 `*_evidence.json`, `agent_model_calls.jsonl`(요청·응답·상태·시간), `scored/*/metrics.json`, `scored_predictions.jsonl`, 실행 로그 `*.log`.

## 4. 결과 (Agent 경로 vs 직접 호출)

| 실행 | 조건 | Acc | Prec | Rec | F1 | macro-F1 | 적합 오탐률 | 위반코드 정확도 | 근거 인용률 | 평균 지연(초) | P95(초) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 직접 호출 | A | 0.7188 | 0.6667 | 0.9412 | 0.7805 | 0.6946 | 0.5333 | 0.4118 | 0.9412 | 5.21 | 7.49 |
| 직접 호출 | B | 0.6250 | 0.5926 | 0.9412 | 0.7273 | 0.5636 | 0.7333 | 0.2941 | 0.9412 | 5.16 | 7.11 |
| 직접 호출 | C | 0.7344 | 0.6735 | 0.9706 | 0.7952 | 0.7087 | 0.5333 | 0.4412 | 0.9706 | 5.17 | 7.49 |
| 직접 호출 | D | 0.6250 | 0.5926 | 0.9412 | 0.7273 | 0.5636 | 0.7333 | 0.2941 | 0.9412 | 4.95 | 6.85 |
| Agent Replay | A | 0.6562 | 0.6154 | 0.9412 | 0.7442 | 0.6102 | 0.6667 | 0.2647 | 0.9412 | 6.21 | 8.01 |
| Agent Replay | B | 0.5938 | 0.5741 | 0.9118 | 0.7045 | 0.5273 | 0.7667 | 0.2353 | 0.9118 | 5.99 | 8.13 |
| Agent Replay | C | 0.6719 | 0.6226 | 0.9706 | 0.7586 | 0.6232 | 0.6667 | 0.2941 | 0.9706 | 5.97 | 7.65 |
| Agent Replay | D | 0.6094 | 0.5849 | 0.9118 | 0.7126 | 0.5514 | 0.7333 | 0.2353 | 0.9118 | 5.75 | 8.03 |
| Agent 동적 | C | 0.6719 | 0.6226 | 0.9706 | 0.7586 | 0.6232 | 0.6667 | 0.2941 | 0.9706 | 6.16 | 7.81 |
| Agent 동적 | D | 0.6094 | 0.5849 | 0.9118 | 0.7126 | 0.5514 | 0.7333 | 0.2353 | 0.9118 | 5.98 | 8.12 |

스키마 실패율은 모든 실행에서 0이고, 검색 실패는 없습니다(Replay·동적). Agent 경로의 정확도는 직접 호출보다 낮습니다. 조건 순위는 직접 호출이 C > A > B = D(B와 D가 모두 0.6250), Agent가 C > A > D > B입니다. 두 경로 모두 C가 가장 높고 A가 그다음이며, CoT를 쓴 B·D가 낮습니다.

## 5. 입력 정합성 (Replay, 64건 × 4조건)

근거 내용과 순서, 시스템 프롬프트, 응답 스키마, 추론 설정(temperature 0, max_tokens 512)은 같았습니다. 차이는 `context` 필드 하나였습니다.

- 직접 호출 프롬프트에는 64건 중 42건의 `context`에 원본 데이터의 상품 정보가 들어 있었습니다(상품 조건+상품명 39건, 제품 사실 2건, 상품명만 1건). 운영 Agent는 `context`를 항상 빈 문자열로 보냅니다(`fixed_review.py:125`, `retrieval_evidence.py:126`). 연동 계약 v0.1·v0.2는 "문맥이 없으면 빈 문자열"로 정하고 있습니다. 운영 코드는 수정하지 않았습니다.
- 입력 일치 22건과 불일치 42건을 나눠 집계했습니다.

| 조건 | 일치 22건 (직접 → Agent) | 불일치 42건 (직접 → Agent) |
| --- | --- | --- |
| A | 정확도 0.636 → 0.636 | 0.762 → 0.667 (오탐률 0.50 → 0.70) |
| B | 0.545 → 0.545 | 0.667 → 0.619 |
| C | 0.682 → 0.636 | 0.762 → 0.690 |
| D | 0.545 → 0.545 | 0.667 → 0.643 |

`context` 차이와 성능 차이는 같이 나타났지만, 이 실험은 인과를 확인하지 않았습니다. 격리 반복 추론(4건 × 3회)에서 `context` 유무로 판정이 바뀐 것은 SYN-CP06-G06-01 한 건이었습니다(빈 `context` 3/3 UNSUITABLE, 상품 정보 포함 3/3 SUITABLE). 나머지 3건은 양쪽 모두 SUITABLE이었고, 본 실행의 UNSUITABLE이 반복에서 재현되지 않았습니다.

## 6. 판정 변화 (직접 호출 → Agent Replay)

| 조건 | 개선 | 악화 | 비고 |
| --- | --- | --- | --- |
| A | 1 (M0258) | 5 | 동일 입력 변동 2건(M0248 악화, M0258 개선), 입력 차이 4건 악화 |
| B | 1 | 3 | 모두 입력 차이 표본 |
| C | 0 | 4 | 동일 입력 1건(M0248), 입력 차이 3건 |
| D | 1 | 2 | 모두 입력 차이 표본 |

동일 입력인데 판정이 바뀐 M0248, M0258은 반복 추론 3회에서 모두 UNSUITABLE이었습니다. 본 실행의 M0258 SUITABLE이 예외이고, vLLM의 비결정성으로 보입니다(원인은 확인하지 않았습니다).

## 7. Stage 2: 실제 보완 검색

- 전체 판정 호출: C 64건, D 64건(합 128회). 128회 모두 HTTP 200, 응답 id 128개 모두 다름, Agent 상태 128건 SUCCEEDED, 모델 실패·스키마 실패·검색 실패 0건. 모델 추론 평균 6.07초, P95 7.88초, 입력 토큰 합 322,156, 출력 토큰 합 27,578.
- R3b 발동 13건 / 미발동 51건(C·D 동일). 보완 검색 호출 13회(표본당 1회, C·D 각각), 실패 0건(0%).
- 실제 `annex_items` 결과는 기존 probe 13건과 청크 목록, 순서, 색인 버전이 모두 같았습니다(13/13).
- 근거 회복: R3b 발동 13건 중 정답 근거를 모두 포함하는 표본이 1건에서 3건으로 늘었습니다(+2).
- 판정: Replay 대비 변화 0건. 정확도·F1·오탐률이 같습니다. 보완 검색은 정답 근거 도달을 2건 늘렸지만 이번 판정에서는 정확도 변화로 이어지지 않았습니다.
- 추가 지연: 보완 검색 호출 자체는 0.001~0.008초(로컬 구조 조회)입니다. 입력 토큰은 C가 A보다 13,873(약 9.7%) 많습니다. 평균 지연의 차이(Replay C 5.97초 vs A 6.21초)는 측정 잡음 범위입니다.
- 입력 4096토큰 초과: C·D 각각 SYN-CP06-G55-02, SYN-CP06-G58-02 2건(최대 5,289). 8192 한도 안이라 실패하지 않았고, 근거 삭제나 프롬프트 변경은 하지 않았습니다. Stage 1 전체에서 4건입니다.

## 8. Stage 3: 완전 live 검색 (8건, 조건 A·C)

- 최초 검색 live 결과가 스냅샷과 같은 것은 8건 중 6건입니다. 나머지 2건은 그래프가 붙이는 별표 조항(A008) 쪽에서만 달랐습니다. M0264는 같은 집합에 순서만 달랐고, SYN-CP06-G78-01은 live 결과가 1건 더 많았습니다.
- 이 2건을 `DENSE_VECTOR_BACKEND=numpy`로 다시 확인한 결과 numpy와 pgvector 결과가 같았습니다. 즉 벡터 백엔드 때문이 아닙니다. 색인 버전은 같았고, 차이는 스냅샷(12/06) 이후의 그래프 상태 또는 검색 코드 변화로 보입니다. 원인은 확정하지 못했습니다.
- 최초 검색 지연: live 4.4~14.0초(첫 호출 33.8초는 워밍업), 스냅샷 기록 0.7~1.6초.
- R3b 발동 6건 / 미발동 2건, 보완 검색 6회, 실패 0건.
- 실패 사례: A 조건 M0234가 `MODEL_FAILED`(`RemoteProtocolError: Server disconnected`)로 끝났습니다. 같은 서버로 이어진 나머지 15회는 모두 200이었고, 평가 분모는 8로 유지했습니다. 원인: 요청 시작 0.61초 만에 연결이 끊겼고(시간 초과 아님), 직전 모델 호출 후 검색으로 연결이 놀고 있던 구간이었습니다. 놀고 있던 연결을 서버가 먼저 닫았을 가능성을 의심하지만 서버 로그로 확인하지 못했습니다(미확인 가설). 운영 워커는 작업 한 건마다 새 클라이언트를 쓰므로 이 실행 방식(한 클라이언트를 여러 표본에 재사용)의 영향이 더 큽니다. 같은 표본만 새 폴더(`live_recheck_M0234_20261207`)에서 다시 실행하자 HTTP 200, SUCCEEDED였습니다(입력 1,757, 출력 250 토큰). 기존 실패 기록(`live_smoke_20261207`)은 그대로 두었고 지표에도 실패로 남아 있습니다.
- 같은 8건의 판정은 직접 호출과 비교해 A 6/8, C 7/8이 같았습니다. 달라진 것은 A의 M0234(실패)와 SYN-CP06-G30-02, C의 M0264입니다.

## 9. 백엔드 통합 테스트 (기존 연동 코드 그대로)

흐름: 로그인 → `POST /api/v1/reviews`(202, `run_003`) → Supervisor 접수(RUNNING) → 워커(`--search live`: KURE 검색 + Neo4j 그래프 확장) → RunPod 판정 → 완료 통지 → `GET /api/v1/review-runs`·`/reviews`.

- 입력: "면역력 강화, 피로회복"(GENERAL_FOOD). 실행 상태 SUCCEEDED, 소요 65.8초(검색기 준비 포함).
- 워커 로그: `POST http://127.0.0.1:18000/v1/chat/completions "HTTP/1.1 200 OK"`, 이어서 `POST /internal/v1/review-runs/run_003/completion "HTTP/1.1 200 OK"`.
- 결과: UNSUITABLE, 인용 근거 `law:426e03491e10c123:B001:R003`, `law:7d237411cc7cb62e:A008:P001:I001`. 백엔드 보고서 조회 200.
- 로컬 개발 DB에 검토 건 `revw_003`/`run_003`이 남았습니다. 기본 개발 계정으로 호출했고 DB 스키마와 마이그레이션은 건드리지 않았습니다. 테스트 후 8000, 9000 서버를 종료했습니다.
- 원본: `tmp/agent_abcd/integration/` (`integration_run_003.json`, `worker_run_003.log`, `report_run_003.json`).
- **저장소 검토용 증빙:** [실행 정제본 JSON](evidence/run_003_sanitized.json)에 원본 세 파일의 SHA-256과 상태 전이, 검색·그래프 확장 로그 시각, 모델·완료 통지 HTTP 상태, 저장된 보고서의 판정·근거 ID를 남겼습니다. [정제 스크립트](../../scripts/export_agent_integration_evidence.py)는 허용한 필드만 추출하며 계정 이름, 광고 원문, 법령 전문, 서버 주소, 인증 정보를 복사하지 않습니다. 원본 파일 자체는 저장소에 올리지 않았습니다.
- 이 한 건은 **부적합** 판정이므로 `legal=null`입니다. 실제 모델을 연결한 적합 → 법무 자동 전환과 재전송·실패 처리까지 검증한 결과로 해석하지 않습니다. 워커 로그의 `graph expansion`은 확장 단계 실행을 보여주지만 Neo4j 쿼리 응답 전문은 담지 않습니다.

## 10. 한계와 후속 과제

- 64건 소표본이고, 정답 적합 30건에 대한 비율입니다. 1~2건 차이는 실행 간 변동 범위에 들 수 있습니다.
- 직접 호출 기준값(PR #139)은 일부 표본에 상품 정보가 들어간 입력의 값입니다. 운영 입력 기준 성능은 이 문서의 Agent 경로 값입니다.
- 후속 과제(이번 실험에서는 하지 않음): ① 상품 정보를 Agent 요청에 전달하는 방법을 별도 과제로 설계, ② B2/D2 프롬프트 실험, ③ 그래프 상태 변화의 원인 확인, ④ 통합 테스트 반복(성공 1건뿐), ⑤ 팀 공통 서빙 환경 구성(HTTPS 프록시, 고정 alias·키).
- 환경 기록: `.env`에 `AGENT_MODEL_BASE_URL`이 두 줄(33행 터널 주소, 36행 자리표시자)이라 마지막 값이 적용됩니다. 실험 중에는 수정하지 않고 환경변수로 주소를 지정했으며, 실험 종료 후 정리가 필요합니다.
- 화면 캡처는 이 실행 환경에서 만들지 못했고, 로그와 JSON 원본으로 대체했습니다.

## 11. 재현 명령

```bash
# Stage 1 (고정 Replay)
python -m scripts.run_agent_abcd --dataset-dir <experiment_conditions> --labels-dir <evaluation_labels> --mode replay --out-dir tmp/agent_abcd/replay_full --compare-dir <직접 호출 결과>
# Stage 2 (동적 보완 검색)
python -m scripts.run_agent_abcd ... --mode dynamic --conditions C D --chunk-root <data_chunking 있는 폴더> --out-dir tmp/agent_abcd/dynamic_full
# Stage 3 (완전 live, 소량)
python -m scripts.run_agent_abcd ... --mode live --conditions A C --ids <표본ID...> --chunk-root <...> --out-dir tmp/agent_abcd/live_smoke
# 비교·증빙
python -m scripts.analyze_agent_vs_direct --agent-dir <결과> --direct-dir <직접 호출 결과> --dataset-dir <experiment_conditions> --out <json>
python -m scripts.agent_run_evidence --run-dir <결과> --env-file .env --out <json>
```

## 12. 산출물 목록 (`tmp/agent_abcd/`, git 추적 제외)

| 실행 | 폴더 | 증빙·분석 |
| --- | --- | --- |
| Stage 1 Replay 64건 × 4 | `replay_full_20261207/` | `replay_full_evidence.json`, `replay_full_analysis.json`, 로그 `replay_full_20261207.log` |
| Stage 2 동적 64건 × C·D | `dynamic_full_20261207/` | `dynamic_full_evidence.json`, `dynamic_full_analysis.json` |
| Stage 3 live 8건 × A·C | `live_smoke_20261207/` (실패 1건 포함, 보존) | `live_smoke_20261207_evidence.json` |
| Stage 3 실패 재검증 | `live_recheck_M0234_20261207/` | `live_recheck_M0234_20261207_evidence.json` |
| numpy 대조 | `live_numpy_check_20261207/` | - |
| 동일 입력 반복 | `repeat_same_input_1~3/`, `context_probe.py`, `context_probe_results.jsonl` | - |
| Smoke | `smoke_replay_1/`, `smoke_dynamic_2/` | `smoke_evidence.json`, `smoke_analysis.json` |
| 통합 테스트 | `integration/` | `integration_run_003.json`, `worker_run_003.log`, `report_run_003.json`, `run_integration.py` |

각 실행 폴더에는 `agent_model_calls.jsonl`(요청·응답·HTTP 상태·시간), `agent_runs.jsonl`, `agent_summary.json`, `request_equivalence.jsonl`, `scored/<조건>/{metrics.json, scored_predictions.jsonl, model_io.jsonl}`이 있습니다. 같은 명령으로 새 폴더에 다시 만들 수 있고, 기존 폴더는 덮어쓰지 않습니다(이미 있으면 중단).

## 13. 보안 검사 (현재 단계에서는 설정을 바꾸지 않음)

- 커밋 후보(수정 4건, 신규 14건)와 이 문서에서 `.env`의 API 키, 토큰, DB 접속 비밀번호 값, `sk-`·`Bearer`·접속 문자열 패턴을 검색했고, 발견된 것이 없습니다. `.env` 자체는 변경 대상에 없습니다.
- `tmp/`는 `.gitignore`(229행) 대상입니다. 산출물 253개 중 `.env` 비밀값과 일치한 파일은 `integration/run_integration.py` 하나였고, 로컬 개발 계정 로그인용 문서화된 시드 비밀번호가 들어 있는 스크립트입니다(공유·커밋 전에 값을 빼야 합니다). 증빙 JSON에는 서빙 주소만 있고 인증 정보는 없습니다.
- Protected Test: 실행기는 `validation` 이외 split이 있으면 중단합니다. 모든 `metrics.json`의 `protectedTestAccessed`가 False이고, 코드·문서에 Protected Test 입력은 없습니다.

## 14. 향후 개선 사항 (최종 마무리 단계에서 처리)

현재 프로젝트 단계에서는 인증과 환경 변수 설정을 유지했고, 아래는 발견만 하고 바꾸지 않았습니다.

1. 로컬 Agent DB 비밀번호가 README에 공개된 개발 계정 비밀번호와 같은 값입니다. 최종 단계에서 분리합니다.
2. `.env`에 `AGENT_MODEL_BASE_URL`이 두 줄이고 마지막 줄(자리표시자)이 적용됩니다. 실험은 환경변수로 주소를 지정해 우회했습니다. 팀 공통 서빙 환경(HTTPS 프록시 주소, 고정 모델 alias, 고정 API 키)을 구성할 때 정리합니다.
3. 통합 테스트 스크립트(`tmp/agent_abcd/integration/run_integration.py`, 커밋 제외)에 개발 계정 로그인 비밀번호가 직접 들어 있습니다. 공유하려면 환경 변수로 받도록 바꿔야 합니다.
4. 상품 정보를 Agent 요청 `context`/`productFacts`로 전달하는 방법은 별도 후속 과제입니다(5절).
5. 한 HTTP 클라이언트를 여러 표본에 재사용하는 평가 실행기는 놀고 있던 연결이 끊길 수 있습니다(8절). 재시도 또는 연결 갱신이 필요한지는 확인하지 않았습니다.
