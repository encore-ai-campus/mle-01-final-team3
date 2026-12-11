# 검색 v17: CP12 잔여 실패의 세 가지 원인 보강 (2026-12-11)

## 0. 요약

- **계기:** CP12 후보(학습 118·검증 78)를 guarded_v16으로 변환해도 정답 근거가 빠지는 39건(잔여 35 + v8 대비 새로 빠진 4). 팀원 전달 파일 `search_gap_v16.json`.
- **v17 규칙:** `guarded_v16` + 아래 세 가지 (opt-in, 운영 기본값 v8은 그대로). [`legal_recall_v17.py`](../../src/retrieval/legal_recall_v17.py)
- **결과:** 39건 중 정답 근거 전부 찾음 0 → **21**. 검색셋 120은 같은 조건 v16 대비 필수 근거 139/147 → 139/147, **잃음 0**, 예외 행 유지 10/10.
- **아직 안 한 것:** 판정 모델 실험, CP10·CP11·CP12 적합 문구 전체 발동 확인(파일이 이 환경에 없음), pgvector 백엔드 재확인.

## 1. 원인과 규칙

| 유형 | 놓친 이유 (v16 코드) | v17 규칙 |
| --- | --- | --- |
| 3호 (일반식품의 건강기능식품 오인) | R012 문지기 `r012_eligible`가 효능 단어 12개(혈행·체지방·면역·피로 …)와 서술어 몇 개만 알아, '수면의 질', '혈액순환', '피부 보습', '면역력을 끌어올리세요'에서 R012가 검색돼도 버렸다. 3호 가설 질의(`functional_food_confusion`)는 좁은 가설이 아니라 예약 자리도 없었다 | `general_functional_claim`: 일반식품·어린이기호식품 + 효능 주제 30개 표 + 효능 서술 → 별표 1 제3호 질의 (좁은 가설). 같은 판단으로 문지기를 넓힘(`r012_eligible_v17`). 영양성분 기능 표시(v13 판단)·효능 서술 뒤 부정에는 켜지지 않음 |
| 4-나 (건강기능식품의 인정받지 않은 기능성) | 이 목을 가리키는 가설 질의가 없었다. 인정번호는 제품 사실(PRODUCT_FACT) 조회에만 쓰였다 | `unrecognized_function`: 인정번호의 인정 기능 문장(제품 사실 원본)과 광고 문구를 같은 효능 주제 표로 바꿔, 인정 기능에 없는 주제가 있으면 별표 1 제4호 나목 질의 (좁은 가설). 인정 기능을 모르면 켜지지 않음 |
| 숫자·단위 문구 | v10 `factual_content`(4호 가목·다목)의 상위 3개(R018·R020·R022)가 예약 3자리를 모두 차지해 같은 문구의 비교(7호) 가설이 자리를 얻지 못했다 | `factual_content`는 상위 2개(4호 가목·다목)만 예약 후보로 둔다. 가설 순서는 v16 그대로 |

질의 문장은 별표 1 해당 목 문장에서 만들었다. 정답·청크 ID는 규칙에 쓰지 않는다.

### 숫자 가설 조정에서 시도한 것

| 안 | 39건 | 120 잃음 |
| --- | ---: | --- |
| 숫자 가설 맨 뒤 + 상위 1개 | 22 | 7행(4-다 R020과 그래프로 붙는 시행령 제2조) |
| 숫자 가설 맨 뒤 + 상위 2개 | 21 | 1행(G54-02 그래놀라 R020) |
| **v16 순서 + 상위 2개 (채택)** | **21** | **0** |

120 검색셋은 '국산 콩 100%' 같은 적합 광고에 4-다 조항을 필수 근거로 둔다. 숫자 가설 2위가 그 4-다(R020)라서 1개로 줄이면 잃는다. 채택안에서는 D30-01(메밀차 100%, 7-나)을 되찾지 못했다.

## 2. 잔여 39건 (`search_gap_v16.json`, 같은 색인·같은 날 v16 대조)

| 유형 | 건수 | v16 | v17 |
| --- | ---: | ---: | ---: |
| 4-나 | 11 | 0 | **11** |
| 3호 | 8 | 0 | **7** (T56 피로회복 젤리 못 찾음) |
| 숫자 문구에서 비교·연구 근거 | 4 | 0 | **3** (T27-02 5-가, T30-02·D27-01 7-가) |
| 그 밖(접객업 비고, 논문 인용 5-가, 외국어 5-마, 2-나 성분, 1-라 제품명 등) | 16 | 0 | 0 |
| 합계 | 39 | 0 | **21** |

못 찾은 18건: T26·D33(접객업 비고), T27-01·D32-02(논문 인용 예외), T32·D28(외국어 5-마), T35(5-나), T36(8호), T38·T39(관절통 싹·변비탈출 제품명 1-라), T48·D21(해열제·감기약 성분 2-나), T56(3호), T58(6호), D27-02(자사 비교 7-가), D30-01(7-나), D34(쌍화 감기차), D35(관절염 1-나).

## 3. 부작용 확인

- **검색셋 120(축산물 제외, 같은 날 같은 조건 v16 대조):** 필수 근거 다 찾은 행 116 → 116, 필수 근거 139 → 139/147, 얻음 0·잃음 0, 예외 행 유지 10/10. 법령 결과가 1개 는 행 12개(숫자 가설이 예약 자리 하나를 덜 써서). 저장: `data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v17/`, `compare_v17_vs_v16.json`.
- **규칙 발동(색인 없이 가설만 비교):** 판정 train 242·합성 검증 40·검색셋 126·판정 val64에서 v16과 다르게 켜진 새 규칙은 val64 2건뿐(M0203 '아토피피부 개선' → 3호, M0279 '피부 보습은 물론 관절 건강까지' 건강기능식품 → 4-나). 둘 다 부적합 문구다. CP07 판정셋에는 1~3호 문구가 거의 없어 적합 광고 발동 확인으로는 약하다.
- 테스트: `tests/test_legal_recall_v17.py` 24개. 전체 테스트 788개 통과. 실패 4개는 v17 변경을 뺀 main에서도 똑같이 실패한다(v16 문서 §3과 같은 4개).

## 4. 남은 것

1. **판정 모델 실험:** 4-나·3호 근거가 들어가도 모델이 그 코드를 고르는지, 적합 건강기능식품 광고에서 4-나로 오판하지 않는지 확인.
2. **적합 문구 발동 확인:** CP10·CP11·CP12 적합 후보 전체로 `general_functional_claim`·`unrecognized_function` 발동이 0건인지 확인(이 환경에 파일 없음).
3. **pgvector:** 이번 비교는 v16·v17 모두 같은 색인을 파일(numpy)로 읽어 돌렸다. 운영 DB(pgvector)로 한 번 더 확인 필요.
4. 효능 주제 표(30개)는 일반 지식으로 만들었다. 표 밖 효능(예: 피로회복을 '원기'로만 쓰는 경우 등)은 여전히 놓칠 수 있다. 인정 기능 문장이 표 밖 주제면 4-나 가설은 켜지지 않는다.
5. 위 '못 찾은 18건'은 다른 유형이라 이번 범위 밖이다. 라벨 검토(`data/cp12_review_notes.json`)를 먼저 해야 할 행이 섞여 있다.

## 5. 재현

```powershell
$env:DENSE_VECTOR_BACKEND = "numpy"
uv run python -m scripts.capture_initial_search --input data/data_evaluation/search_baseline/cp07_search126/inputs/search_input.jsonl --ids "<축산물 6건을 뺀 120개 ID>" --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 --legal-strategy guarded_v17 --out-dir data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v17
uv run python -m scripts.compare_initial_search_versions --base <같은 조건 v16 저장본> --candidate data/data_evaluation/search_baseline/cp07_search126/initial_search_guarded_v17/initial_search.jsonl --answer data/data_evaluation/cp07_final/tasks/CP07_team_search_AI_VERIFIED/answer_key/search.jsonl --out data/data_evaluation/search_baseline/cp07_search126/compare_v17_vs_v16.json
```

39건은 `search_gap_v16.json`의 id·text·productCategory·recognitionNo로 같은 형식 입력(asOfDate 2026-12-05)을 만들어 같은 명령으로 돌렸다. 정답은 `missingGoldLawIds`가 법령 결과(`LEGAL_PROVISION`) 안에 모두 있으면 통과로 셌다.
