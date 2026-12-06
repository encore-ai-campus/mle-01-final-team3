# 판정 검증 64건 최초 검색 고정 (CP07 최종 데이터셋, 2026-12-06)

대상: 모델·Supervisor 담당. 근거 계약: [실험 계약 초안](cot_react_experiment_contract.md) · [검색 준비](cot_react_search_prep_2026-12-05.md).

A/B/C/D가 같은 근거에서 시작하도록, CP07 판정 검증 입력 64건의 최초 검색 응답을 저장했다. **채점이 아니라 공통 입력 고정**이 목적이다. 아래 도달률은 진단값이다.

## 1. 입력

| 묶음 | 행 | 원본 (CP07 ZIP 안) | 정답 성격 |
| --- | ---: | --- | --- |
| `approved_baseline` | 24 | `data/judge/baseline_validation_input.jsonl` | 사람 승인 (부적합 13 / 적합 11) |
| `ai_verified` | 40 | `data/judge/validation_input.jsonl` | AI proxy (부적합 21 / 적합 19) |

- 원본: `AdGuard_CP07_FINAL_TEAM_DATASETS.zip` (`468702c2…`). 저장소에는 [data/data_evaluation/cp07_final/](../../data/data_evaluation/cp07_final/)에 **Test를 빼고** 풀어 두었다.
- 변환: [`scripts/build_cp07_judge_search_input.py`](../../scripts/build_cp07_judge_search_input.py)가 ZIP에서 `id`·`model_input`만 읽어 `{id, text, productCategory, recognitionNo, asOfDate}`로 바꾼다. `answer_key/`·`evidence/`·`test_only/`는 열지 않는다.
- 운영 검색 요청은 광고 문구·제품 분류·인정번호·기준일만 쓴다. AI_VERIFIED 입력의 제품명·`conditions`(제품 사양 설명)는 검색 요청에 실리지 않는다. 판정 프롬프트에 넣을지는 모델 담당이 정한다(A/B/C/D 모두 같게).
- 승인 24건은 저장소 `model_gold_v1` 검증 37건의 부분집합이다. 저장소에만 있는 13건은 CP07에서 빠졌다(사유 확인 필요).

## 2. 실행 설정

```powershell
uv run python -m scripts.capture_initial_search --input data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl --split validation --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 --repeat-check --out-dir data/data_evaluation/cot_react/judge_cp07_val64/initial_search
```

- 색인 `…178dd5f712d2…d3ba3904c924…` 고정, 법령 전략 `guarded_v8`, 그래프 확장 켬(Aura `9ce17d97`), 대상 `LEGAL_PROVISION` topK 5·`REFERENCE_CASE` topK 3, `IN_FORCE`. 전부 `manifest.json`에 기록.
- 코드 커밋 `fe3c030` + 이번에 추가한 스크립트 2개(검색 코드는 변경 없음, 그래서 provenance의 `git_dirty=true`).

## 3. 산출물 (`data/data_evaluation/cot_react/judge_cp07_val64/`)

| 파일 | 내용 |
| --- | --- |
| `inputs/judge_search_input.jsonl`, `inputs/input_manifest.json` | 변환 입력 64건과 원본 ZIP·파일 해시 |
| `initial_search/initial_search.jsonl` | 표본별 요청·응답 원문과 SHA-256 (A/B/C/D 공통) |
| `initial_search/manifest.json` | 색인·전략·그래프·입력 해시·출력 해시 |
| `initial_search_check.json`, `initial_search_per_sample.csv` | 수집 점검과 정답 근거 도달 진단 ([`scripts/check_cp07_initial_search.py`](../../scripts/check_cp07_initial_search.py)) |

## 4. 점검 결과

| 항목 | 승인 24 | AI 40 | 전체 |
| --- | --- | --- | --- |
| 응답 `FOUND` | 24/24 | 40/40 | 64/64 |
| 같은 요청 재실행 동일 | 24/24 | 40/40 | 64/64 |
| 그래프 짝 조항 `USED` | 24/24 | 40/40 | 64/64 |
| 근거 부족 규칙 v1-1 발동 | **0/24** | **0/40** | **0/64** |
| 정답 근거 1개 이상 도달 | 9/19 | 18/40 | 27/59 |
| 정답 근거 전부 도달 | 7/19 | 17/40 | 24/59 |
| └ 부적합 행만, 전부 도달 | 5/13 | 13/21 | 18/34 |
| `ReplaySearch` 재생 (표본당 4회, A/B/C/D 자리) | | | 256회 호출, 누락 0 |
| 검색 지연 p50 / 최대 | 1.0초 / 2.1초 | 0.9초 / 1.7초 | |

- 분모 59: 승인 24건 중 정답 `evidenceIds`가 비어 있는 5건은 제외했다.
- 놓친 정답 근거는 대부분 시행령 별표 1(`426e…:B001`)과 시행령 제2조(`426e…:A002`)다. AI 40건에서는 **적합 정답 행 15건이 예외 조항 근거를 못 받았다**.
- 근거 ID 비교는 `search_from_retrieval`과 같은 `law:{chunkId}` 규칙을 썼다.

## 5. 모델·Supervisor 담당이 알아야 할 것

1. **재생 방법은 그대로다.** `ReplaySearch(read_jsonl("initial_search.jsonl"))`를 `evaluate_with_search(job, search, judge, as_of=표본 asOfDate)`에 넘기고, 실행 후 `misses == []`를 확인한다. `job`은 `src.model.build_finetune_data.make_job`에 `inputs/judge_search_input.jsonl` 행을 넣어 만든다(요청이 저장본과 같아야 재생된다).
2. **현재 근거 부족 규칙 v1로는 C=A, D=B가 된다.** 64건 모두 법령 `FOUND`이고 조항 위치가 있는 후보가 있어 규칙 1이 한 번도 안 걸린다. 제품 사실 규칙 2도 인정번호가 있는 행이 0건이라 안 걸린다. ReAct 효과를 보려면 **적용 조건·예외 부족 규칙(계약 §3-3)을 월요일 전에 정해야** 한다. 정답 근거를 못 받은 행의 다수가 예외 조항이라 이 규칙의 대상과 겹친다. → 후보 규칙과 64건 발동·보완 검색 진단: [규칙 3번 후보](cot_react_rule3_candidates_2026-12-06.md)
3. 단, 정답 근거 도달 여부를 재검색 조건으로 쓰면 정답 누수다. 규칙은 검색 응답 필드(`conditions`, `applicability`, `allowedCodes` 등)만으로 판별해야 한다.
4. AI 40건 정답은 proxy다. 주 지표는 승인 24건으로 보고, 두 묶음을 합산하지 않고 따로 표기한다.

## 6. 평가셋 관련 확인 요청 (평가셋 담당)

- ReAct 정답 `more_search_candidate`가 60건 중 58건 null이라 동봉 `cp07_evaluate_predictions.py --task react`가 2건만 채점한다. `action_before_supplementary`·`post_search_expected` 기준 채점으로 바꿔도 되는지.
- ReAct 입력의 `initial_observation_evidence_ids`가 모두 비어 있고 최초·보완 관찰은 `answer_key/`에만 있다. 모의 검색 fixture로 분리해 써도 되는지.
- 동봉 평가 스크립트는 판정 `evidenceIds`(근거 인용)를 채점하지 않는다.
- 저장소 `model_gold_v1` 검증 37건 중 13건이 CP07 승인 검증 24건에서 빠진 사유.
