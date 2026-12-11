# 검색 v16: CP10·CP11 재변환 잔여 실패 21건 (2026-12-09)

## 0. 요약

- **계기:** 학습 데이터 재변환(CP10 recovery + CP11 신규)에서 v14로도 정답 근거를 못 찾은 부적합 21건(1-다 10, 2-가 8, 1-라 2, 2-나 1). 21건 모두 v14 규칙이 하나도 켜지지 않았다.
- **v16 규칙:** `guarded_v14` + 아래 네 가지 (opt-in, 운영 기본값 v8은 그대로). [`legal_recall_v16.py`](../../src/retrieval/legal_recall_v16.py)
- **결과:** 공유받은 71건 중 정답 근거 전부 찾음 50 → **71**(기존 회복 50건 잃음 0). 검색셋 120은 같은 날 v14 대비 필수 근거 138 → 139/147, 잃음 0, 바뀐 행 1개. 적합 광고 166건에서 새 규칙 발동 0건.
- **아직 안 한 것:** 판정 모델 실험, 축산물·CP11 적합 문구 발동 확인(CP11 적합 문구는 받지 못함).

## 1. 원인과 규칙

| 유형 | 건수 | 왜 놓쳤나 | v16 규칙 |
| --- | ---: | --- | --- |
| 2-가 | 8 | 총명탕·사물탕·경옥고 같은 한약 처방명은 문장 의미 검색으로 별표 1 제2호 가목과 이어지지 않는다 | `herbal_name`: 고시 별표 1 「한약의 처방명 및 이와 유사명칭」 표 행에서 이름 132개를 읽어 문구와 맞춘다(이름 뒤가 다른 말로 이어지면 제외: '성장환경'). 맞으면 2-가 가설 질의 + 그 표 행 1개 덧붙임 |
| 1-다 | 10 | 증상 단어(속쓰림·근육통·쌕쌕거림·막힌 코)와 서술(낮춰요·줄이는·완화·뚫어 주는·더는 느껴지지 않는)이 v14 목록 밖 | `disease_symptom_relief`: 질병명 + 12자 안 + 증상을 덜어 준다는 서술. 단어를 하나씩 더하지 않고 '질병명 앞, 완화 서술 뒤' 틀로 잡음. 질병명 목록 확장(식도염·통풍·건선·편두통·수족구 등 일반 질병명) |
| 1-라 | 2 | 식도염·'솔루션'이 목록 밖 | 질병명 확장 + 제품명 꾸밈말에 '솔루션' |
| 2-나 | 1 | "의약품입니다" 단정 표현 | `medicine_identity` ('의약품이 아닙니다'는 켜지지 않음) |

이름 목록은 코드에 적지 않고 색인 청크에서 읽는다. 운영 색인(noparent)에는 표 전체 청크가 없어서 제목이 든 첫 행(`…:B001:R001`)으로 표를 찾는다. 정답·청크 ID는 규칙에 쓰지 않는다.

### 예약 자리 (통풍 사례)

"통풍으로 붓고 아픈 발가락에 효능"은 규칙이 켜지고 가설 질의 1위가 정답(1-다 R005)이었지만, 원 질의 상위 5칸이 모두 판정 행이라 예약이 들어갈 자리가 없었다(판정 행은 보호돼 빠지지 않음). v16만 `replace_broader`를 켠다: 좁은 가설이 찾은 구체 행은 **자기보다 덜 구체적인, 코드가 있는 판정 행**(법 제8조제1항 각 호, 별표 "N." 머리 행)을 대신할 수 있고, 빠지는 행의 코드는 남은 근거가 모두 덮어야 한다. 이 사례에서는 법 제8조제1항제1호가 빠지고 R005가 들어갔다(별표 "1." 머리 행이 같은 코드를 덮음).

## 2. 공유받은 71건 (`v14_failure_transitions.csv`, 같은 색인·같은 날 v14 대조)

| | v14 | v16 |
| --- | ---: | ---: |
| 정답 근거 전부 찾은 행 | 50/71 | **71/71** |
| v14 회복 50건 유지 | – | 50/50 |
| 잔여 실패 21건 회복 | – | 21/21 (1-다 10, 2-가 8, 1-라 2, 2-나 1) |

"CP10 기존 통과 → v13·v14 새 실패" 1건(위염 속쓰림 감자즙)도 1-다 규칙으로 돌아왔다.

## 3. 부작용 확인

- **규칙 발동(적합 광고):** 판정 train 59, 합성 검증 19, CP10 재변환 적합 88 = 166건에서 v14와 다르게 켜진 경우 0건. 부적합 쪽에서는 위 21건 외에 3건이 새로 켜짐(관절염 통증을 줄여 → 1-다, 수족구병 예방을 위해 → 1-라, 검은깨 음료는 의약품입니다 → 2-나).
- **검색셋 120(축산물 제외, 같은 날 v14 대조):** 바뀐 행 1개(SYN-CP06-G27-02, R005 얻음). 필수 근거 다 찾은 행 115 → 116, 필수 근거 138 → 139/147, 잃음 0, 예외 행 유지 10/10. 같은 날 v14와 어제 v14 저장본은 120행 모두 같았다.
- 테스트: `tests/test_legal_recall_v16.py` 22개. 전체 테스트 755개 통과. 실패 4개는 v16 변경을 뺀 main에서도 똑같이 실패한다(`test_evidence_contract::test_new_index_with_same_model`, `test_dense_index`의 2개, `test_fusion::test_subset_bm25_preserves_full_corpus_article_context`).

## 4. 남은 것

1. **판정 모델 실험:** 검색이 정답 근거를 넘겨도 모델이 그 코드를 고르는지는 확인하지 않았다. 특히 2-가는 표 행(처방명)과 별표 1 2-가를 함께 읽어야 한다.
2. **CP11 적합 문구 발동 확인:** 받은 파일에 CP11 적합 문구가 없어 CP10 적합 88건까지만 확인했다. 재변환 전체 328건으로 다시 돌려 적합 발동 0건인지 확인 필요.
3. 질병명 목록은 일반 지식으로 넓혔지만 완전하지 않다. 목록 밖 질병명(예: 희귀 질환)은 여전히 v14와 같다.
4. 고시 별표 1 나·다목(공진·경옥 + 제형명 조합, 예: 경옥탕)은 이름 일치에 넣지 않았다.

## 5. 재현

```powershell
uv run python -m scripts.capture_initial_search --input data/data_evaluation/search_baseline/cp07_search126/inputs/search_input.jsonl --ids "<축산물 6건을 뺀 120개 ID>" --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 --legal-strategy guarded_v16 --out-dir data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v16
uv run python -m scripts.compare_initial_search_versions --base <같은 날 v14 저장본> --candidate data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v16/initial_search.jsonl --answer data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl --out data/data_evaluation/search_baseline/cp07_search126/compare_v16_vs_v14.json
```

71건은 CSV의 id·text·productCategory로 같은 형식 입력(asOfDate 2026-12-05)을 만들어 같은 명령으로 돌렸다. 정답은 CSV `goldEvidenceIds`, 법령 결과(`LEGAL_PROVISION`) 안에 모두 있으면 통과로 셌다.
