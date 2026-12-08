# 같은 입력 반복 실행: 최종 판정·보고서 일치 (Validation 64, 2026-12-07)

## 결론

같은 64건을 운영 Agent 경로로 두 번 실행했습니다. **64건 모두 단계마다 완전히 같았습니다.** 같은지 본 단계는 최초 검색, 보완 검색, 모델 요청, 모델 원문 응답, 판정, 위반 코드, 인용 근거, 사유 문장입니다. 두 실행 사이에 RunPod 서버를 다시 켰는데도 결과가 같았습니다.

## 실행 조건 (두 회차 동일)

| 항목 | 값 |
| --- | --- |
| 경로 | 운영 Agent 코드(`evaluate_with_search` → `judge_with_http` → 가드레일), `scripts/run_agent_abcd.py --mode live --conditions C` |
| 최초 검색 | 실제 검색(live), guarded_v8, 그래프 확장 사용, `DENSE_VECTOR_BACKEND=pgvector`, Neo4j `9ce17d97`(조회만) |
| 색인 | `dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549` (두 회차 기록 일치) |
| 보완 검색 | R3b + `annex_items` 실제 호출(표본당 최대 1회) |
| 판정 프롬프트 | baseline |
| 모델 | `qwen25-base` = Qwen2.5-7B-Instruct, revision `a09a35458c702b33eeacc393d103063234e8bc28`, 어댑터 없음. 실행 전 `/v1/models`로 확인 |
| 서빙 | RunPod vLLM, 프록시 주소(`.env`의 `AGENT_MODEL_BASE_URL`) |
| 생성 조건 | temperature 0, max_tokens 512, 응답 스키마 v3 |
| 평가 입력 | 검증 64건, CP08 패키지 `experiment_conditions`(체크섬 일치)·`evaluation_labels`. `context=""`(운영 Agent 방식) |
| 코드 | 커밋 `b4948e7` |
| 시작 시각(UTC) | 1회차 05:32, 2회차 06:00 |

## 결과

### 단계별 일치

| 단계 | 일치 |
| --- | --- |
| 최초 검색 근거(목록·순서) | 64/64 |
| 보완 검색 결과(발동 13건) | 64/64 |
| 모델 요청(메시지 전체) | 64/64 |
| 모델 원문 응답 | 64/64 |
| 판정 | 64/64 |
| 위반 코드 | 64/64 |
| 인용 법령 근거 | 64/64 |
| 인용 사례 | 64/64 |
| 사유 문장(보고서 본문) | 64/64 |

- 두 회차는 서로 다른 실제 모델 호출입니다. 회차별 64회, 응답 id 128개가 모두 다르고 겹치는 id는 0개입니다(캐시 재사용 아님).
- 두 회차 모두 Agent 상태 64건 SUCCEEDED입니다. 형식 오류, 검색 실패, 모델 실패는 0건입니다.

### 지표 (두 회차 동일)

| 지표 | 값 |
| --- | --- |
| 정확도 | 0.6406 |
| Precision / Recall / F1 | 0.600 / 0.971 / 0.742 |
| macro-F1 | 0.576 |
| 적합 오탐률 | 0.733 (정답 적합 30건 중 22건을 위반으로 판정) |
| 대표 위반 코드 정확도 | 0.294 |
| 정답 근거 검색 도달률 | 0.588 |
| 정답 근거 인용률 | 0.971 |
| 판정 분포 | UNSUITABLE 55, SUITABLE 9 |
| 모델 추론 평균 / P95 | 6.24초 / 8.07초 (1회차), 6.30초 / 8.04초 (2회차) |
| 표본당 Agent 처리 평균 | 9.84초 (1회차), 10.19초 (2회차) |

## 해석과 한계

- 이 설정에서는 같은 입력을 다시 넣으면 판정과 보고서 내용이 그대로 재현됩니다. 시연이나 재평가 때 결과가 바뀔 걱정은 작습니다.
- 앞선 Agent 평가(`agent_abcd_val64_2026-12-07.md` 6절)에서는 같은 입력인데 판정이 바뀐 표본이 1건(M0258) 있었습니다. 이번 두 회차에서는 그런 변동이 없었습니다. vLLM의 비결정성이 완전히 없다는 뜻은 아닙니다.
- 반복 일치는 정답률과 별개입니다. 적합 오탐률 0.733은 그대로 높습니다. 오탐 개선은 별도 과제입니다.
- 지표가 앞선 Agent 동적 C(정확도 0.6719)와 다릅니다. 이번에는 최초 검색까지 실제로 다시 실행했습니다(앞선 동적 C는 12/06 스냅샷). 원인은 따로 확인하지 않았습니다.
- 두 번 반복입니다. 더 많이 반복하면 드문 변동이 보일 수 있습니다.
- 백엔드 보고서 화면까지 거치는 통합 흐름은 이번 범위가 아닙니다. 여기서 "보고서"는 Agent가 돌려주는 판정 결과(판정·위반 코드·사유·인용 근거)입니다.

## 재현

```bash
python -m scripts.run_agent_abcd --dataset-dir <cp08pkg>/experiment_conditions --labels-dir <cp08pkg>/evaluation_labels \
  --mode live --conditions C \
  --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 \
  --out-dir tmp/repeat_val64_20261207/run1   # 2회차는 run2
python -m scripts.compare_agent_repeat_runs --runs tmp/repeat_val64_20261207/run1 tmp/repeat_val64_20261207/run2 \
  --condition C --out tmp/repeat_val64_20261207/compare_run1_run2.json
```

산출물(`tmp/repeat_val64_20261207/`, git 추적 제외): `run1/`, `run2/`(각 `agent_model_calls.jsonl`, `agent_runs.jsonl`, `live_initial_search.jsonl`, `live_supplement_responses.jsonl`, `scored/C/`), 실행 로그 `run1.log`·`run2.log`, 비교 결과 `compare_run1_run2.json`, 1건 사전 점검 `smoke/`.

참고: 처음 시도한 2회차는 실행 중 RunPod가 닫혀 25건째부터 502 오류로 실패했습니다. 결과가 저장되기 전이라 폐기했고, 서버를 다시 켠 뒤 처음부터 다시 실행했습니다.
