# 최초 검색 누락 진단 1·2단계 (CP07 검색셋 120건 + 판정 검증 64건, 2026-12-06)

대상: 검색·그래프 담당, 참고: Supervisor·모델·평가셋 담당. 배경: [규칙 3번 후보](cot_react_rule3_candidates_2026-12-06.md)에서 보완 검색으로 회복되지 않은 근거가 최초 검색의 문제로 확인됨.

**이 문서는 진단만 한다. 검색 동작은 바꾸지 않았다.** CoT·ReAct 실험은 기존에 고정한 최초 검색을 그대로 쓴다.

## 0. 요약

- 검색셋 120건에서 필수 근거를 모두 받은 행은 **75/120(62.5%)**, 필수 근거 단위로는 79/147이다. 판정 64건과 겹치지 않는 92건만 봐도 60/92로 비슷하다.
- 근거를 잃는 지점은 근거 종류에 따라 뚜렷이 갈린다.
  - **건강기능식품 공전**: 22개 전부 후보 풀(대개 1~6위)에는 있었는데, **최종 5칸 선택 단계에서 밀려났다**. 판정 행 3칸 예약 뒤 남은 2칸을 다른 문서와 다투고, 영양성분 예외 보존이 마지막 칸을 가져간다.
  - **시행령 별표 1 판정 행**: 놓친 37개 중 10개는 판정 행 순위 10위 안(자리 문제), **27개는 10위 밖(질의 불일치)**이다. 10위 밖의 대부분은 **4호(16)와 7호(8)**다.
  - **시행령 조문(제2조 등)**: 6개 모두 상위 100 후보에도 없다(질의 불일치).
- 판정 64건에서도 같은 패턴이 나온다. 4호 질의 불일치 18, 공전 선택 탈락 5, 조문 미검색 13.
- 다음 단계 우선순위: ① 공전 선택 단계 수정(**§6에서 `guarded_v9`로 진행: 검색셋 75→82/120, 손실 0**) ② 4호·7호 판정 행 질의 보강(**§7에서 `guarded_v10`으로 진행: 검색셋 82→105/120**) ③ 판정 행 근접 탈락 자리 조정(**§8: 효과 없어 미반영**) ④ 별표 4-다↔제2조 그래프 연결(**§9에서 `guarded_v11`로 진행, 로컬 Neo4j**) ⑤ 라벨·범위 불일치는 평가셋 담당 확인.

## 1. 데이터 사용 원칙

| 용도 | 데이터 | 비고 |
| --- | --- | --- |
| 개발 (패턴·원인 분석, 이후 수정 선택) | CP07 검색셋 train 88건 | AI_VERIFIED proxy 정답 `required_evidence_ids` |
| 선택 확인 | 검색셋 synthetic_validation 32건 | |
| 독립 확인 | 판정 검증 64건 | 이미 놓친 행을 봤으므로 참고용 |
| 사용 안 함 | Test | |

- 검색셋 126건 중 **축산물(`LIVESTOCK_FOOD`) 6건은 제외**했다. 운영 검토 요청(`ReviewJob`)이 건강기능식품·일반식품·어린이 기호식품만 받아서 운영 경로로 처리할 수 없다. 분류를 임의로 바꾸지 않았다.
- 판정 64건과 ID나 그룹(SYN-CP06-Gxx)이 겹치는 검색셋 28행은 따로 표시하고, 겹치지 않는 92행 집계를 함께 냈다.
- 최초 검색 설정은 CoT 실험과 같다(색인 `…d3ba3904c924…`, guarded_v8, 그래프 켬, 법령 topK 5, 사례 topK 3). 120건 모두 FOUND, 반복 실행 동일, 그래프 USED.

## 2. 1단계 — 필수 근거 도달률

| 구간 | 행 단위: 필수 근거 전부 | 행 단위: 1개 이상 | 근거 단위 |
| --- | --- | --- | --- |
| 전체 120 | 75/120 (62.5%) | 78/120 | 79/147 |
| train 88 | 59/88 (67.0%) | 61/88 | 62/108 |
| synthetic_validation 32 | 16/32 (50.0%) | 17/32 | 17/39 |
| 판정 64건과 무관한 92 | 60/92 (65.2%) | 62/92 | 63/114 |

## 3. 2단계 — 근거를 잃은 단계

진단 방법: 수집한 요청을 같은 설정으로 다시 실행하면서 법령 검색 단계 함수(후보 풀 검색, R012 검사, 적용 범위 정렬, 판정 행 예약, 영양성분 예외 보존)를 **진단 프로세스 안에서만** 감싸 중간 결과를 남겼다. 감싼 실행의 최종 응답은 스냅샷과 **SHA-256까지 같았다**(검색셋 120/120, 판정 64/64).

### 3-1. 근거 종류 × 잃은 단계 (필수 근거 개수)

| 근거 종류 | 받음 | 선택 단계에서 잘림 | 후보 풀(상위 100)에 없음 | 범위·날짜 제외 | 색인에 없음 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **검색셋 120** | | | | | |
| 시행령 별표 1 판정 행 | 79 | 37 | 0 | 0 | 0 |
| 건강기능식품 공전 | 0 | **22** | 0 | 0 | 0 |
| 시행령 조문(제2조 등) | 0 | 0 | **6** | 0 | 0 |
| 개별인정원료 소비자 리포트 | 0 | 0 | 0 | 3 | 0 |
| **판정 64** | | | | | |
| 시행령 별표 1 판정 행 | 25 (그래프 2 포함) | 33 | 0 | 0 | 0 |
| 건강기능식품 공전 | 0 | 5 | 0 | 0 | 0 |
| 시행령 조문 | 0 | 0 | 13 | 0 | 0 |
| 원료인정현황(제품 사실) | 0 | 0 | 0 | 0 | 2 |

R012 검사에서 빠진 필수 근거는 두 데이터 모두 0개다.

### 3-2. 공전: 후보 풀에는 있는데 선택에서 밀림

검색셋 공전 필수 근거 22개의 후보 풀 순위는 대부분 1~6위다(13위·16위 각 1개). 그런데 적용 범위 정렬 뒤 2~18위로 내려가고, 최종 5칸에 하나도 남지 않았다. 예시(SYN-CP06-G01-01, 건강기능식품 비타민 B12):

| 단계 | 상위 결과 |
| --- | --- |
| 적용 범위 정렬 후 | 다른 법령 별표 행(`dce2…:B001:R099`), **공전 S0353**, … |
| 판정 행 3칸 예약 후 | 별표 1 R003·R038, 조문 I003 (예약 3) + `dce2…R099`, **공전 S0353** |
| 영양성분 예외 보존 후 (최종) | 별표 1 R003·R038, 조문 I003, `dce2…R099`, **별표 1 R013(3호 가목 예외)** ← 공전 자리를 가져감 |

법령 5칸 중 3칸이 판정 행 예약이라, 판정 행이 아닌 근거는 2칸을 두고 다툰다. 여기에 예외 보존이 1칸을 더 쓴다. 공전은 영양성분 예외(별표 1 3호 가목)가 성립하는지 판단하는 데 필요한 근거인데, 예외 조항이 그 근거를 밀어내는 구조다.

### 3-3. 별표 1 판정 행: 순위 분포와 호

판정 행은 판정 행 집합 전체를 순위로 매긴 뒤 상위에서 3칸을 예약한다. 놓친 판정 행의 판정 행 순위와 호는 다음과 같다.

| | 10위 이내 (자리 문제) | 10위 밖 (질의 불일치) |
| --- | --- | --- |
| 검색셋 120 | 10개 — 4호 5, 7호 3, 1호 1, 2호 1 | 27개 — **4호 16, 7호 8**, 5호 1, 6호 1, 머리행 1 |
| 판정 64 | 8개 — 1호 2, 4호 2, 8호 2, 5호 1, 7호 1 | 25개 — **4호 18**, 7호 3, 머리행 2, 1호 1, 5호 1 |

- 받은 판정 행은 5호(48)가 가장 많다. 5호가 가장 잘 잡히는 반면 4호(거짓·과장, 허가·신고 사항과 다른 표현)와 7호(비교·부당 비교)는 질의와 잘 맞지 않는다.
- 4호 문제는 판정 64건에서 본 "사실 진술형 광고에서 4-다를 못 받음"과 같은 패턴이 **검색셋에서도 반복된다**. 64건에만 있는 현상이 아니다.

### 3-4. 시행령 조문: 후보 풀에도 없음

제2조(표시·광고 대상 사항) 같은 조문은 광고 문구와 어휘가 겹치지 않아 상위 100 후보에도 들어오지 않는다. 검색 질의 수정보다는 별표 1 4호 다목("제2조 각 호의 사항")과 제2조를 그래프로 이어, 4-다가 오면 짝 조항 확장으로 붙이는 편이 맞다.

### 3-5. 라벨·범위 불일치 (검색 수정 대상 아님)

| 건 | 내용 | 확인 요청 |
| --- | --- | --- |
| 축산물 6건 | 운영 `ReviewJob`이 받지 않는 분류 | 운영 지원 여부(Supervisor) 또는 평가셋 제외 |
| 개별인정원료 소비자 리포트 3개(1행) | 색인에서 참고 범위 문서인데 정답이 법령 근거로 요구 | 평가셋 담당 |
| 원료인정현황 2개(판정 64) | 제품 사실 근거인데 일반식품 행이라 제품 사실 검색이 안 됨 | 평가셋 담당 |

## 4. 3단계 우선순위 (제안, 미실행)

| 순위 | 대상 | 근거 | 수정 후보 | 위험 |
| --- | --- | --- | --- | --- |
| 1 | 공전 선택 탈락 | 22개(11행), 후보 풀 대부분 1~6위 | 예외 보존이 공전 근거를 밀어내지 않게 하기 / 판정 행이 아닌 상위 근거 최소 칸 보장 / 건강기능식품·영양성분 표현이면 topK 확대 | 낮음. 후보가 이미 있어 순서만 조정 |
| 2 | 4호·7호 판정 행 질의 불일치 | 검색셋 24개, 판정 64에서 21개 | 사실 진술(수치·단위, 인증·수상·특허, 원재료) 가설 질의 추가, 4호·7호 안내서 예시 문구 보강 | 중간. 다른 호 순위가 밀릴 수 있어 5호 회귀 확인 필요 |
| 3 | 판정 행 근접 탈락(10위 이내) | 검색셋 10개 | 예약 3칸 → 4칸, 또는 호마다 1칸 | 중간. 프롬프트 길이 증가 |
| 4 | 시행령 조문 미검색 | 검색셋 6, 판정 64에서 13 | 그래프에 별표 1 4-다 → 시행령 제2조 연결(그래프 담당) | 낮음. 4-다가 먼저 와야 효과 |
| 5 | 라벨·범위 불일치 | §3-5 | 평가셋 담당 확인 | — |

채택 기준은 수정 전에 정한다. 예: train에서 필수 근거 전부 도달률 +X%p 이상이면서 기존에 받던 근거 손실 0~1개, 행당 법령 결과 수 증가 없음(또는 +1 이내). synthetic_validation으로 선택하고, 판정 64건은 마지막에 한 번 확인한다. 바뀐 검색은 새 버전으로 고정하며, CoT 실험이 끝나기 전에는 실험 기준선에 섞지 않는다.

## 5. 재현과 파일

```powershell
uv run python -m scripts.build_cp07_judge_search_input --task search --zip "<CP07 ZIP 경로>" --out data/data_evaluation/search_baseline/cp07_search126/inputs/search_input.jsonl
```
```powershell
uv run python -m scripts.capture_initial_search --input data/data_evaluation/search_baseline/cp07_search126/inputs/search_input.jsonl --ids "<축산물 6건을 뺀 120개 ID>" --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 --repeat-check --out-dir data/data_evaluation/search_baseline/cp07_search126/initial_search
```
```powershell
uv run python -m scripts.diagnose_search_stage_loss --run-dir data/data_evaluation/search_baseline/cp07_search126 --answer data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl
```
```powershell
uv run python -m scripts.summarize_search_stage_loss --run-dir data/data_evaluation/search_baseline/cp07_search126 --exclude-ids-from data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl
```

판정 64건은 `--run-dir data/data_evaluation/cot_react/judge_cp07_val64`와 판정 정답 두 파일(`judge_baseline_validation.jsonl`, `judge_ai_validation.jsonl`)로 같은 진단을 돌렸다.

| 파일 | 내용 |
| --- | --- |
| [`scripts/diagnose_search_stage_loss.py`](../../scripts/diagnose_search_stage_loss.py) | 단계별 손실 진단 (운영 코드 변경 없음, 응답 해시 일치 확인) |
| [`scripts/summarize_search_stage_loss.py`](../../scripts/summarize_search_stage_loss.py) | 근거 종류·구간별 집계 |
| [`scripts/build_cp07_judge_search_input.py`](../../scripts/build_cp07_judge_search_input.py) | `--task search` 추가 (판정 변환 결과는 해시 동일) |
| `data/data_evaluation/search_baseline/cp07_search126/` | 입력, 최초 검색 스냅샷 120건, `stage_loss.jsonl`, `stage_loss_summary.json` |
| `data/data_evaluation/cot_react/judge_cp07_val64/stage_loss*.json(l)` | 판정 64건 같은 진단 |

## 6. 3단계 ① 공전 선택 조정 결과 (`guarded_v9`, 2026-12-06)

**기본 전략은 바꾸지 않았다.** 운영·CoT 실험 기준선은 계속 `guarded_v8`이고, `guarded_v9`는 `--legal-strategy guarded_v9`로만 켠다. 질의·후보 풀·판정 행 예약은 v8과 같고, 선택 단계만 바뀐다([`src/retrieval/legal_selection_v9.py`](../../src/retrieval/legal_selection_v9.py)).

### 6-1. 추가로 확인한 원인

- 공전 청크는 조문 번호 없이 쪽 번호만 있어서, "조문 번호가 있는 청크 우선" 정렬에 의해 유기식품법 시행규칙·식품위생법 같은 무관한 조문 뒤로 밀렸다(예: SYN-CP06-G02-01, 후보 풀 1위 → 정렬 후 13위).
- 공전 정답은 행마다 **같은 원료 항목의 두 청크**다. 하나는 원료 제목("1-12 비타민 B12")이고, 다른 하나는 "3) 제품의 요건(기능성 내용)"이다. 요건 청크는 후보 1위로 잘 찾지만, 짧은 제목 청크는 순위가 5~16위다.

### 6-2. 후보 비교 (train 88로 선택)

| 후보 | 내용 | 필수 근거 전부 찾은 행 | 공전 | 손실 | R013 유지 | 결과 수 증가 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 기준 (v8) | | 59 | 0/16 | — | 6/6 | — |
| S | 제품 전용 문서를 공통 조문보다 앞에 | 59 | 3/16 | 0 | — | 0 |
| E | 예외 행이 제품 전용 문서를 밀어내지 않음 | 59 | 1/16 | 0 | — | 0 |
| S2E | S + 제품 전용 문서는 검색 순위대로 + E | 60 | 8/16 | 0 | 0/6 | 0 |
| S2EH | S2E + 원료 제목 청크 1개 추가 | 65 | 13/16 | 0 | **0/6** | 최대 +1 |
| **S2KH (채택)** | S2 + **예외 행은 제품 전용 1순위만 보호** + 원료 제목 추가 | **65** | **12/16** | **0** | **6/6** | **최대 +1** |
| S2AH | S2 + 바꿀 자리가 없으면 예외 행을 덧붙임 + 원료 제목 | 65 | 13/16 | 0 | 6/6 | 최대 +2 (기준 초과) |

S2EH는 공전을 가장 많이 찾았지만, v8이 일부러 넣는 영양성분 예외 행(별표 1 R013)을 6행 모두에서 뺐다. 그래서 S2KH를 채택했다.

### 6-3. `guarded_v9` 운영 코드 결과 (새 스냅샷, 기준 스냅샷과 비교)

| 구간 | 필수 근거 전부 찾은 행 | 근거 단위 | 얻음 / 잃음 | R013 유지 | 행당 법령 결과 |
| --- | --- | --- | --- | --- | --- |
| train 88 (선택) | 59 → **65** | 62 → 74 /108 | 12 / **0** | 6/6 | 7.02 → 7.11 (8행 +1) |
| synthetic_validation 32 (확인) | 16 → **17** | 17 → 20 /39 | 3 / **0** | 1/1 | 6.91 → 6.94 (1행 +1) |
| 검색셋 전체 120 | 75 → **82** | 79 → 94 /147 | 15 / **0** | 7/7 | 6.99 → 7.07 |
| 판정 64 (마지막 1회) | 23 → 23 | 25 → 25 /78 | 0 / **0** | 3/3 | 6.77 → 6.78 (1행 +1) |

- 두 스냅샷 모두 반복 실행에서 같은 응답이 나왔다(120/120, 64/64). 그래프는 모든 표본에서 USED였다.
- 진단 스크립트에서 함수를 바꿔 끼워 낸 숫자와 운영 코드 결과가 같았다.

### 6-4. 판정 64건에서 회복되지 않은 공전 5개 (다음 후보, 미반영)

| 표본 | 원인 | 비고 |
| --- | --- | --- |
| M0248, M0250 | **일반식품** 광고다. 건강기능식품 전용 문서는 일반식품에서 뒤로 보내도록 설계돼 있다 | 정답이 공전을 요구하는 이유는 영양성분 기능 표시 예외(3-가) 때문이다. 예외 질의가 걸렸을 때만 공전을 허용할지 별도로 판단해야 한다 |
| M0270, SYN-CP06-G25-01 | 같은 고시의 **"제4(시험법)" 문서**가 후보 순위에서 앞서 자리를 가져갔다 | train의 G20도 같은 원인이다. 판정 64건을 본 뒤 찾은 원인이라 이번에는 반영하지 않았다. 다음에 train으로 다시 선택해야 한다 |

### 6-5. 재현

```powershell
uv run python -m scripts.capture_initial_search --input data/data_evaluation/search_baseline/cp07_search126/inputs/search_input.jsonl --ids "<축산물 6건을 뺀 120개 ID>" --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 --legal-strategy guarded_v9 --repeat-check --out-dir data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v9
```
```powershell
uv run python -m scripts.compare_initial_search_versions --base data/data_evaluation/search_baseline/cp07_search126/initial_search/initial_search.jsonl --candidate data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v9/initial_search.jsonl --answer data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl --out data/data_evaluation/search_baseline/cp07_search126/compare_guarded_v9.json
```

| 파일 | 내용 |
| --- | --- |
| [`src/retrieval/legal_selection_v9.py`](../../src/retrieval/legal_selection_v9.py) | v9 선택 규칙 (정답·청크 ID 목록 미사용) |
| `src/retrieval/search_evidence.py` | `legal_strategy="guarded_v9"` 추가, 구조로 찾은 청크도 날짜·범위 정책과 원문 검증을 거침 |
| [`tests/test_legal_selection_v9.py`](../../tests/test_legal_selection_v9.py) | 정렬·예외 보호·제목 붙이기 8개 |
| [`scripts/compare_initial_search_versions.py`](../../scripts/compare_initial_search_versions.py) | 두 스냅샷 비교 (구간·근거 종류·얻음/잃음·R013·결과 수) |
| `…/cp07_search126/initial_search_guarded_v9/`, `…/judge_cp07_val64/initial_search_guarded_v9/` | v9 최초 검색 스냅샷 |
| `…/compare_guarded_v9.json` (두 폴더) | 비교 결과 |

**채택 여부:** 운영 기본값을 v9로 바꾸는 결정은 Supervisor 담당과 함께 한다. CoT A/B/C/D 실험은 v8 스냅샷을 그대로 쓴다.

## 7. 3단계 ② 4호·7호 질의 보강 결과 (`guarded_v10`, 2026-12-06)

`guarded_v10` = `guarded_v9`(공전 선택 조정) + 별표 1 제4호·제7호 가설 질의다([`src/retrieval/legal_recall_v10.py`](../../src/retrieval/legal_recall_v10.py)). 기본 전략은 계속 `guarded_v8`이고, `--legal-strategy guarded_v10`으로만 켠다.

### 7-1. 원인

train에서 4·7호 목 행을 놓친 21행 중 **15행은 v8 가설 질의가 하나도 켜지지 않았다.** 놓친 표현은 세 묶음이다.

| 묶음 | 예 (train) | 놓친 목 |
| --- | --- | --- |
| 비교 대상 불명확 | "다른 회사 김치보다", "어느 브랜드 곡물바보다", "시중 유자차보다" | 7-가 (R037) |
| 수치 진술 | "원재료 배합의 24%", "착즙액 80 mL", "우리밀 100%", "12개월까지" | 4-가 (R018), 4-다 (R020) |
| 수상·인증 | "장관상을 받은", "식품의약품안전처 인증" | 4-마 (R022) |

별표 1 해당 목 문장으로 만든 질의는 판정 행 집합에서 그 목을 1~2위로 찾았다. 하지만 일반 가설로 넣으면 원 질의·예시 문구와 RRF로 섞여 순위가 희석됐다. 그래서 v8의 질병 예방·비교 수량처럼 **좁은 가설**로 다뤘다. 좁은 가설은 상위 3개를 판정 행 목록 앞에 두고 구체 행으로 예약한다.

### 7-2. 추가한 규칙

| 규칙 | 광고 문구 패턴 (공백 제거 후) | 질의 (별표 1 문장 기반) |
| --- | --- | --- |
| `factual_content` | 숫자+단위(`%`, `mg`, `g`, `mL`, `μg`, `kcal`, `개월`, `년` 등) | 허가받거나 신고한 원재료 함량 사항과 다르게 표현하거나 사실과 다른 내용으로 표현하는 거짓 과장된 표시 광고 |
| `award_certification` | `상을받`, `장관상`, `청장상`, `처장상`, `수상`, `인증`, `선정`, `특허`, `보증` | 정부 또는 관련 공인기관의 수상 인증 보증 선정 특허와 관련하여 사실과 다른 내용으로 표현하는 표시 광고 (v8 `unsupported_award`를 대신함) |
| `comparison_target` | `다른`·`어느`·`어떤`·`타`·`시중`·`일반`·`기존`·`경쟁` 뒤 12자 안의 `보다` | 비교표시 광고 비교대상 및 비교기준이 명확하지 않거나 비교내용 및 비교방법이 적정하지 않은 표시 광고 |

새 규칙은 질병 예방·치료 가설 다음, 기존 가설보다 앞에 두고 3개로 자른다.

### 7-3. 후보 비교 (train 88로 선택, 기준 v9)

| 후보 | 필수 근거 전부 찾은 행 | 별표 1 | 잃음 | 행당 법령 결과 |
| --- | ---: | ---: | ---: | ---: |
| v9 | 65 | 62/86 | — | 7.11 |
| C / F / A (일반 가설) | 66 / 66 / 67 | 63 / 62 / 64 | 0 / 1 / 0 | 7.09~7.15 |
| Cn / Fn / An (각각 좁은 가설) | 73 / 70 / 69 | 70 / 71 / 66 | 0 / 1 / 0 | 6.83~7.14 |
| **CAFn (셋 다 좁은 가설, 채택)** | **82** | **83/86** | **1** | **6.72** |

F 질의 문장은 판정 행 집합에서 4-가·4-다가 1·2위로 나오도록 다듬었다. 처음 문장은 7-나가 1위였다.

### 7-4. `guarded_v10` 운영 코드 결과 (새 스냅샷)

| 구간 | v8 → v9 → **v10** (필수 근거 전부 찾은 행) | 별표 1 근거 (v9 → v10) | v9 대비 얻음 / 잃음 | 행당 법령 결과 (v8 → v10) |
| --- | --- | --- | --- | --- |
| train 88 (선택) | 59 → 65 → **82** | 62 → 83 /86 | 22 / 1 | 7.02 → 6.72 |
| synthetic_validation 32 (확인) | 16 → 17 → **23** | 17 → 26 /30 | 9 / **0** | 6.91 → 6.81 |
| 검색셋 전체 120 | 75 → 82 → **105** | 79 → 109 /116 | 31 / 1 | 6.99 → 6.74 |
| 판정 64 (마지막 1회) | 23 → 23 → **29** | 25 → 40 /58 | 15 / **0** | 6.77 → 6.63 |

- 진단 스크립트에서 함수를 바꿔 끼워 낸 숫자와 운영 코드 결과가 같았다. 두 스냅샷 모두 반복 실행에서 같은 응답이 나왔다(120/120, 64/64).
- **잃은 근거 1개**는 SYN-CP06-G15-01(train)의 별표 1 R003(1-가)이다. 건강기능식품 광고의 "10 μg"에 `factual_content`가 켜졌고, 그 상위 3개(4-가·4-다·4-마)가 예약 3칸을 모두 가져갔다. "골다공증 발생 위험 감소"는 기존 질병 예방 규칙(“예방” 필요)에 걸리지 않는 표현이다.
- 영양성분 예외 행(R013)은 원래 있던 행에서 모두 남았다(검색셋 7/7, 판정 3/3).
- 결과 수가 줄어든 것은 좁은 가설이 구체 목 행을 예약하면서 그래프 짝 조항이 붙는 머리 행이 덜 들어오기 때문으로 보인다(미확인).

### 7-5. 한계와 판정 쪽 확인 사항

- **규칙은 위반 신호가 아니다.** 판정 64건에서 새 규칙은 적합 30건 중 12건, 부적합 34건 중 10건에서 켜졌다. 적합 광고에도 4·7호 위반 조항이 근거로 더 자주 보이므로, **적합 문장 오탐률에 주는 영향은 모델 담당이 v10 스냅샷으로 판정을 돌려 확인해야 한다.**
- 규칙 패턴은 train 사례를 보고 만들었다. 선택 확인용 32건과 판정 64건에서도 유지됐지만, 두 데이터 모두 같은 CP07 합성 방식이다. 실제 광고에서는 숫자+단위가 훨씬 흔해서 `factual_content`가 대부분 켜질 수 있다.
- 남은 누락은 대부분 시행령 제2조(조문 미검색, 그래프 연결 과제)와 공전(§6-4)이다.

### 7-6. 재현과 파일

```powershell
uv run python -m scripts.capture_initial_search --input data/data_evaluation/search_baseline/cp07_search126/inputs/search_input.jsonl --ids "<축산물 6건을 뺀 120개 ID>" --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 --legal-strategy guarded_v10 --repeat-check --out-dir data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v10
```
```powershell
uv run python -m scripts.compare_initial_search_versions --base data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v9/initial_search.jsonl --candidate data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v10/initial_search.jsonl --answer data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl --out data/data_evaluation/search_baseline/cp07_search126/compare_v10_vs_v9.json
```

| 파일 | 내용 |
| --- | --- |
| [`src/retrieval/legal_recall_v10.py`](../../src/retrieval/legal_recall_v10.py) | 4·7호 가설 규칙, 좁은 가설 집합 |
| `src/retrieval/legal_recall_v8.py` | `narrow_head_ids`·`narrow_query_heads`에 좁은 가설 집합 인자 추가 (기본값은 v8 그대로) |
| `src/retrieval/search_evidence.py` | `legal_strategy="guarded_v10"` |
| [`tests/test_legal_recall_v10.py`](../../tests/test_legal_recall_v10.py) | 규칙 발화·순서·상한·v8 기본값 유지 5개 |
| `…/initial_search_guarded_v10/` (검색셋·판정 64 폴더) | v10 최초 검색 스냅샷 |
| `…/compare_v10_vs_v9.json`, `…/compare_v10_vs_v8.json` (두 폴더) | 비교 결과 |

**채택 여부:** 운영 기본값 변경은 Supervisor 담당과, 오탐률 영향은 모델 담당과 함께 정한다. CoT A/B/C/D 실험은 v8 스냅샷을 그대로 쓴다. v10 스냅샷으로 판정을 따로 돌리면 "검색 개선이 판정에 주는 효과"를 따로 잴 수 있다.

## 8. 3단계 ③ 판정 행 몰림 (2026-12-06) — 수정하지 않음

**결론: 몰림은 누락의 원인이 아니어서 코드를 바꾸지 않았다.** 칸을 비워 줘도 그 자리에 정답이 아닌 다른 호가 들어갔다.

### 8-1. 현황 (v10 스냅샷)

| | 예약 칸이 한 호에 몰린 행 | 그 때문에 다른 호 정답을 놓친 것으로 보이는 행 |
| --- | ---: | ---: |
| 검색셋 120 (v8 → v10) | 26 → 43 | 4 → 2 (train G05, G15) |
| 판정 64 (v8 → v10) | 17 → 28 | 9 → 6 (참고만, 설계에 쓰지 않음) |

v10에서 몰림은 늘었지만, 별표 1을 놓친 행 자체는 크게 줄었다(검색셋 34 → 6행). train에서 한 행이 같은 호의 정답을 3개 이상 요구한 경우는 없다(최대 2개, 3행).

### 8-2. 후보 비교 (train 88, 기준 v10)

| 후보 | 내용 | 필수 근거 전부 찾은 행 | 별표 1 | 잃음 | 행당 법령 결과 |
| --- | --- | ---: | ---: | ---: | ---: |
| v10 | | 82 | 83/86 | — | 6.72 |
| D2 | 예약 칸에 같은 호는 최대 2개 | 82 | 83/86 | 0 | 7.03 |
| D1 | 예약 칸에 같은 호는 최대 1개 | 79 | 77/86 | **6** (4-다 5개 등) | 7.53 |
| S4 | 예약 칸 3 → 4 | 82 | 83/86 | 0 | 8.19 |

- D2·S4 모두 얻은 근거가 0이다. G15는 비운 칸에 7-나(R038)가, G05는 2-다(R010)가 들어갔다. 정답인 1-가(R003)·5-아(R031)는 판정 행 순위가 낮아서, 칸을 늘리거나 비워도 닿지 않는다.
- D1은 4-가·4-다처럼 한 호의 두 목이 함께 필요한 행을 깨뜨린다.
- 그래서 남은 두 행은 **자리 문제가 아니라 질의 문제**다(G15 "골다공증 발생 위험 감소" → 질병 예방 규칙 미발화, G05 "피부 보습" → 5-아 질의 없음). 선택 확인용·판정 64 확인은 채택 후보가 없어 돌리지 않았다.

## 9. 3단계 ④ 4-다 → 시행령 제2조 그래프 연결 (`guarded_v11`, 로컬 Neo4j, 2026-12-06)

`guarded_v11` = `guarded_v10` + 그래프 조항 인용 확장이다. 로컬 Neo4j `core`에서 측정한 뒤 **팀 Aura(`9ce17d97`)에도 적재했다(§10).** 기본 전략은 계속 `guarded_v8`이다.

### 9-1. 원인

- 4-다(R020) 원문은 "제2조 각 호의 사항을 … 사실과 다른 내용으로"인데, 그래프에는 조항끼리의 인용 관계가 없었다. 있던 것은 `DEFINED_BY`(위반 유형 ↔ 별표 행·법 제8조)뿐이다.
- 정답에서 제2조는 항상 4-다와 함께 나온다(제1호 18번, 제2호 1번).
- 로컬 `core`에는 4-다(R020)의 `LegalProvision` 노드와 4-다 `DEFINED_BY`가 없었다(그래프 품질 문제, 이번에 노드만 MERGE).

### 9-2. 수정

1. **그래프 적재** ([`src/graph_loading/provision_references.py`](../../src/graph_loading/provision_references.py))
   - 법령 청크에서 같은 문서 안 "제N조 각 호" 인용을 규칙으로 찾아 `(LegalProvision)-[:REFERENCES {citation, rule_version}]->(LegalProvision 호)`로 적재한다.
   - 「다른 법령」이나 "법 제N조" 인용은 버린다.
   - 결과는 38개 관계, 출발 조항 10개다. 별표 1 4-다·4-라 → 시행령 제2조 제1~5호 외에, 식품위생법·어린이식생활법 등 같은 형태의 인용이 있다.
2. **검색** (`guarded_v11`)
   - 선택 결과가 `REFERENCES`로 가리키는 조항 중 1개를 덧붙인다(최대 +1). 그래프 장애가 나면 확장만 생략한다.
   - 호 선택은 처음에 광고 문구 유사도로 했으나, "인증" 광고에 제5호(축산물 인증), 수치 광고에 제3호(유전자변형)가 붙어 train 3건 중 1건만 맞았다.
   - 그래서 제2조는 조문 내용 낱말로 고른다([`legal_reference_v11.py`](../../src/retrieval/legal_reference_v11.py)).
     - 제조일·소비기한·"N개월까지" → 제2호
     - 유전자변형 → 제3호
     - 이력추적 → 제4호
     - 그 밖 → 제1호
     - 제5호(축산물 인증)는 고르지 않는다.

### 9-3. 결과 (운영 코드 `guarded_v11` vs `guarded_v10`, 둘 다 로컬 `core` 그래프)

| 구간 | 필수 근거 전부 찾은 행 | 시행령 제2조 | 잃음 | 제2조가 붙은 행 | 행당 법령 결과 |
| --- | --- | --- | ---: | ---: | --- |
| train 88 (선택) | 82 → **85** | 0 → **3/3** | 0 | 38 | 6.72 → 7.15 |
| synthetic_validation 32 (확인) | 23 → **26** | 0 → **3/3** | 0 | 12 | 6.81 → 7.19 |
| 판정 64 (마지막 1회) | 29 → **36** | 0 → **7/13** | 0 | 20 | 6.62 → 6.94 |

- v10을 로컬 그래프로 돌린 값은 Aura 그래프 v10 스냅샷 값과 같았다(train 82, 확인 23, 판정 29). 위 비교는 그래프 차이가 아니라 v11 효과다.
- 판정 64에서 남은 제2조 6개는 4-다 자체가 검색되지 않은 행이다.
- 제2조가 붙은 행의 대부분은 정답 라벨에 제2조가 없다. 법적으로는 4-다가 가리키는 조항이라 맞는 근거지만, 근거 인용 적합성 채점이 "정답에 없는 인용"을 감점하는지 모델 담당과 확인해야 한다.
- 이 결과는 운영 코드로 직접 낸 값이다(함수 교체 없음). 스냅샷 파일은 아직 수집하지 않았다.

### 9-4. 남은 일

- ~~Aura 적재~~, ~~4-다 `DEFINED_BY`~~: §10에서 처리했다.
- 스키마 설계서에 `REFERENCES` 관계를 추가한다.

### 9-5. 재현

```powershell
uv run python -m src.graph_loading.provision_references --target local --database core
```

v11 비교는 `SEARCH_GRAPH_NEO4J_URI/USER/PASSWORD`를 로컬 값으로, `SEARCH_GRAPH_NEO4J_DATABASE=core`로 두고, `EvidenceSearchService(legal_strategy="guarded_v10" / "guarded_v11")`로 v10 스냅샷의 요청을 다시 실행해 정답과 비교했다.

| 파일 | 내용 |
| --- | --- |
| [`src/graph_loading/provision_references.py`](../../src/graph_loading/provision_references.py) | `REFERENCES` 추출·적재 |
| `src/retrieval/graph_expansion.py` | `referenced_provisions()` (REFERENCES 조회) |
| [`src/retrieval/legal_reference_v11.py`](../../src/retrieval/legal_reference_v11.py) | 제2조 호 선택 규칙 |
| `src/retrieval/search_evidence.py` | `legal_strategy="guarded_v11"` |
| `tests/test_provision_references.py`, `tests/test_legal_reference_v11.py`, `tests/test_graph_expansion.py` | 인용 추출·호 선택·그래프 조회 |

## 10. 그래프 정비: Aura 적재와 누락 위반 유형 6개 (2026-12-06)

### 10-1. `REFERENCES` Aura 적재

`python -m src.graph_loading.provision_references --target aura`로 38개를 적재했다(이전 0개). 함께 새로 만든 조항 노드는 4개다(`426e…:B001`, `…:B001:R020`, `4b2f…:B001`, `…:B001:R009`). 운영 검색기의 그래프 확장기가 Aura에서 4-다 → 제2조 제1~5호를 읽는 것을 확인했다.

### 10-2. 누락 위반 유형 6개 (`DEFINED_BY` 52 → 64)

- **원인:** 위반 유형 시드(`data/ontology_validation/law_violation_mapping.json`)는 백엔드 `VIOLATION_CODES`가 25개이던 때 만들어졌다. 이후 백엔드에 **2-나·4-다·5-가·5-마·5-바·5-사**가 추가됐는데 시드에는 반영되지 않았다(`backend_completeness_check.status = 확인_필요`로 남아 있었음). 그래서 그래프에 이 6개 위반 유형과 `DEFINED_BY`가 없었다.
- **수정:**
  - 매핑에 6개 코드를 추가했다. 이름은 별표 1 원문 요약이다.
  - 완결성 상태를 `해결(2026-12-06)`로 바꿨다.
  - `scripts/load_violation_type_seed_to_neo4j.py`로 로컬 `core`와 Aura에 적재했다(31개 코드, 60개 연결).
  - 시드 테스트의 개수(25 → 31, 48 → 60)를 갱신하고 4-다 → R020 확인을 추가했다.
- **확인:** 두 DB 모두 `DEFINED_BY` 64개다. 4-다 짝 조회가 법 제8조제1항제4호와 별표 1 R020을 돌려준다.

### 10-3. 영향

| 대상 | 영향 |
| --- | --- |
| CoT A/B/C/D 실험 | **없음.** 고정한 v8 스냅샷을 재생(ReplaySearch)한다 |
| 운영 워커 (v8, Aura 그래프) | 별표 1 2-나·4-다·5-가·5-마·5-바·5-사 행이 검색되면 법 제8조 짝 조항이 붙는다. 같은 요청을 지금 다시 수집하면 v8 스냅샷과 다를 수 있다 |
| `guarded_v11` (Aura 그래프) | 로컬 측정과 같다. 선택 확인용 26/32(제2조 3/3), 판정 64는 36/59(제2조 7/13), 잃은 근거 0. 행당 결과는 짝 조항이 늘어 +0.1~0.15개 |
