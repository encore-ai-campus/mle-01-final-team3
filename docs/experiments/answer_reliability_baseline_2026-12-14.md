# 답변 신뢰성 지표와 채점 도구 확인 (2026-12-14)

검색 결과 재구성·다단계 추론을 넣기 전에, "판정이 근거로 뒷받침되는가"를 재는 기준을 정했다.

> 아래 숫자는 **채점 도구 동작 확인용**이다. 비교 기준값이 아니다. v17(guarded_v17_llm) 고도화가 끝나 main에 들어가면, 같은 64건으로 "v17·묶기 전"과 "v17·묶은 후"를 판정 서버 한 번에 나란히 돌려 진짜 기준값과 2단계 효과를 함께 잰다.

- 채점 코드: `scripts/answer_reliability.py` (테스트 `tests/test_answer_reliability.py`, CI에서 실행)
- 데이터: CP07 판정 검증 64건(사람 승인 24 + AI 검증 40), 이미 돌려 둔 판정 결과 7개를 다시 채점만 함(모델·검색 새로 호출 안 함). Test 40은 열지 않음.
- 결과 파일: `data/data_evaluation/cot_react/judge_cp07_val64/answer_reliability_20261214.json`

## 지표

| 지표 | 뜻 |
|---|---|
| 믿을 수 있는 답 비율 | 맞힌 코드를 받은 근거가 받쳐 주거나, 적합을 적합으로 맞힌 비율(전체 대비) |
| 근거가 받쳐 준 비율 | 부적합 답 중, 인용한 법령의 허용 코드에 고른 코드가 들어 있는 비율 |
| 괜한 경보 | 부적합 답 중 정답이 적합인 비율 |
| 구체 근거 인용 | 코드 하나만 가리키는 근거(별표1 목 행 등)를 인용한 비율 |
| 두 단계 인용 | 별표1 행과 법 제8조 제1항 호를 둘 다 인용한 비율 |
| 두 단계 근거가 검색에 있음 | 정답 코드의 별표1 행·법 8조 호가 둘 다 검색 결과에 있는 비율 |
| 정답 근거 검색됨/못 찾음 → 코드 정확도 | 검색 성공 여부에 따라 나눈 코드 정확도 |

## 도구 확인용 값 (12-07 판정 결과 재채점, qwen25-base, 조건 A)

| 지표 | v8ctl | v12 | v13 |
|---|---|---|---|
| 믿을 수 있는 답 비율 | 0.41 | 0.45 | 0.48 |
| 근거가 받쳐 준 비율 | 1.00 | 1.00 | 1.00 |
| 괜한 경보 | 0.37 | 0.39 | 0.36 |
| 구체 근거 인용 | 0.69 | 0.82 | 0.82 |
| 두 단계 인용 | 0.10 | 0.12 | 0.13 |
| 두 단계 근거가 검색에 있음 | 0.56 | 0.76 | 0.76 |
| 정답 근거 검색됨 → 코드 정확도 | 0.78 (18건) | 0.75 (24건) | 0.71 (24건) |
| 정답 근거 못 찾음 → 코드 정확도 | 0.00 (16건) | 0.00 (10건) | 0.00 (10건) |

base A/B/C/D 결과는 JSON 파일에 함께 있다(B·D는 믿을 수 있는 답 0.28).

## 읽는 법

1. **"근거가 받쳐 준 비율"은 늘 1.00이다.** 판정 모델 출력 형식이 받은 근거 ID와 허용 코드 안에서만 고르게 막혀 있어서다. 그래서 이 데이터에선 구분력이 없고, 형식 제한이 없는 모델(OpenAI 등)을 잴 때만 의미가 있다.
2. **진짜 문제는 "근거와 맞지만 틀린 답"이다.** 64건 중 틀린 코드 12~22건, 괜한 경보 16~22건. 모델이 받은 후보 중 엉뚱한 것을 고른다.
3. **정답 근거를 못 찾으면 한 건도 못 맞힌다.** 검색이 1차 관문이다.
4. **두 단계 근거는 76% 검색되지만 13%만 같이 인용된다.** 다단계 추론(별표1 행 → 법 조항으로 이어 확인)이 끼어들 여지가 크다.

## v17 측정 때 볼 숫자

- 2단계(결과 묶기): 괜한 경보·틀린 코드가 줄고, 믿을 수 있는 답 비율이 오르는지.
- 3단계(다단계 추론): 두 단계 인용 비율이 오르고, 정답 근거를 못 찾은 경우에 "근거 부족"으로 멈추는지.
- 아직 없는 것: 같은 입력을 여러 번 돌렸을 때 답이 같은지(반복 안정성), 사례 인용(caseIds)이 맞는지.

## 2단계 준비: 근거 묶기(grouped) 실험 옵션

- 코드: `src/supervisor/evidence_grouping.py`, 프롬프트 변형 `grouped`(`src/supervisor/experiment_options.py`, 운영 기본값 아님)
- 판정 입력의 근거 목록은 그대로 두고 요약 두 개를 덧붙인다. 응답 스키마도 그대로다.
  - `codeCandidates`: 코드 하나만 가리키는 구체 근거가 있는 코드. 두 단계(별표 행 + 법 8조 호)가 갖춰진 코드부터.
  - `broadOnly`: 여러 코드를 함께 허용하는 넓은 근거만 있는 코드. 근거별로 한 번만 적는다.
- 서버 없이 v13 입력 64건으로 확인한 것(판정 안 함):
  - 근거 목록·정답은 64건 모두 원래와 같다.
  - 입력 길이 평균 1.22배(최대 1.43배). 코드별로 모두 펼쳤을 때는 1.47배·후보 평균 11개라 넓은 근거를 따로 뺐다.
  - 후보 평균 3.2개(최대 5), 넓은 근거 평균 1.7개.
  - 위반 34건 중 정답 코드가 `codeCandidates`에 24건(맨 앞 13건), `broadOnly`에만 4건, 아예 없음 6건(검색 문제).
- v17 측정 때 만드는 법:

```
python -m scripts.build_grouped_condition --in <조건 폴더>/eval-retrieved.jsonl --out <새 조건 폴더>/eval-retrieved.jsonl
```

  같은 서버 세션에서 원래 조건 폴더(묶기 전)와 새 조건 폴더(묶은 후)를 조건 A로 각각 돌리고 `scripts.answer_reliability`로 나란히 채점한다.

## 왜 v17이 아니라 v13 입력으로 준비했나

1. **v17 판정 결과가 없다.** 신뢰성은 "검색 → 판정 모델" 결과로 잰다. 64건에 대해 판정까지 돌려 둔 것은 12-07의 v8ctl·v12·v13뿐이다. v17은 검색 결과도, 판정 결과도 아직 없다.
2. **v17이 아직 바뀌는 중이다.** guarded_v17_llm(규칙 + LLM 의심 조항)은 `feat/search-llm-fallback` 브랜치에 있고 main에 들어가지 않았다. 판정 모델 팀 요청(8차: 기능성 규칙만 켜졌을 때 LLM 호출, 제3호 표현 추가)도 남아 있다. 지금 재면 다음 수정 때 다시 재야 한다.
3. **판정 서버 비용은 한 번만 쓰고 싶다.** 판정은 원격 GPU 서버(RunPod)에서 돈다. 묶기 전·후를 v17 확정 후 한 번에 돌리면 서버를 한 번만 켜면 된다.
4. **만든 코드는 검색 버전과 상관없다.** 채점 도구와 근거 묶기는 검색 결과 형식(근거 ID·허용 코드)만 읽는다. v13 입력은 판정에 쓰지 않았고, 코드가 제대로 도는지 확인하는 연습용으로만 썼다. v17에서도 코드를 고칠 필요가 없다.

## v17 완성 후 할 일

1. `feat/search-llm-fallback`이 main에 들어가면 이 브랜치를 main 위로 옮긴다.
2. 64건 최초 검색을 guarded_v17_llm으로 새로 저장한다.

```
uv run python -m scripts.capture_initial_search --input data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl --index-version <색인> --legal-strategy guarded_v17_llm --out-dir data/data_evaluation/cot_react/judge_cp07_val64/initial_search_guarded_v17_llm
```

3. 그 저장본으로 조건 A 입력(묶기 전)을 만든다.

```
uv run python -m scripts.build_cp08_condition_a_from_snapshot --snapshot data/data_evaluation/cot_react/judge_cp07_val64/initial_search_guarded_v17_llm/initial_search.jsonl --inputs data/data_evaluation/cot_react/judge_cp07_val64/inputs/judge_search_input.jsonl --base <CP08 패키지>/experiment_conditions/eval-retrieved.jsonl --out <v17 조건 폴더>/eval-retrieved.jsonl
```

4. 같은 입력으로 묶은 후 입력을 만든다.

```
uv run python -m scripts.build_grouped_condition --in <v17 조건 폴더>/eval-retrieved.jsonl --out <v17 grouped 조건 폴더>/eval-retrieved.jsonl
```

5. 판정 서버를 켜고, 같은 세션에서 두 폴더를 조건 A로 각각 돌린다(`scripts.evaluate_cp08_conditions --conditions A`).
6. 두 결과를 나란히 채점한다.

```
uv run python -m scripts.answer_reliability "v17=<묶기 전 결과>/A/scored_predictions.jsonl" "v17_grouped=<묶은 후 결과>/A/scored_predictions.jsonl" --out data/data_evaluation/cot_react/judge_cp07_val64/answer_reliability_v17.json
```

7. 판단 기준: "믿을 수 있는 답 비율"이 오르고 "괜한 경보"·"틀린 코드"가 줄면서 "위반 놓침(MISSED_VIOLATION)"이 늘지 않으면 grouped를 채택 후보로 올린다. 64건이라 몇 건 차이는 흔들림일 수 있으니, 바뀐 행을 직접 열어 본다.
