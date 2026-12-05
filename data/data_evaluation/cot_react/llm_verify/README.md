# llm_verify E0/E1 프롬프트 비교

계약: [CoT·ReAct 실험 계약 §4](../../../../docs/experiments/cot_react_experiment_contract.md) · 코드: [`scripts/llm_verify_cot_experiment.py`](../../../../scripts/llm_verify_cot_experiment.py)

- **E0**: `src/data_extraction/llm_verify.py`의 `SYSTEM_PROMPT`를 그대로 사용합니다. 운영 코드는 수정하지 않았습니다.
- **E1**: E0의 판정 기준 본문은 글자 그대로 두고, 후보마다 ①원문 위치 → ②광고 문구 여부 → ③OCR 교정 가능성을 순서대로 확인한 뒤 판정하도록 지시합니다. 확인 결과는 `reason`에 쓰고, `reason`을 `verdict`보다 먼저 작성하게 합니다. 응답 형식은 E0와 같은 `VerifyResponse`/`ClaimVerdict`입니다.
- 두 조건은 같은 입력 파일, 같은 `build_user_prompt`, 같은 후처리 `apply_verdicts`(원문 일치 가드, `pending` 유지)를 사용합니다.

## 파일

| 경로 | 내용 |
| --- | --- |
| `inputs/llm_verify_input_<set>.jsonl` | 고정 입력: 표본 ID, 청크 ID, OCR 원문(해시), 규칙 후보, 규칙 추출 레코드 |
| `inputs/llm_verify_gold_draft_<set>.jsonl` | **사람 검수용 후보별 정답표 초안**(`review_status=PENDING`) |
| `smoke_gold_ocr6_20261205/llm_verify_E0.jsonl`, `llm_verify_E1.jsonl` | 후처리 전 후보별 원시 판정(reject 포함), 원시 응답, 토큰, 시간, 오류 |
| `smoke_gold_ocr6_20261205/final_E0.jsonl`, `final_E1.jsonl` | 운영 후처리를 적용한 최종 추출 결과 |
| `smoke_gold_ocr6_20261205/manifest.json`, `metrics_smoke.json` | 실행 정보, 스모크 집계(정확도 없음) |

`<set>`의 의미는 다음과 같습니다.

- `gold_ocr6`: `extraction_gold_v1.jsonl`의 OCR 승인 6청크(개발 표본)
- `holdout_ocr`: `extraction_eval/holdout_chunks.jsonl`의 OCR 10청크. 개발 표본과 겹치지 않으며, 사람이 검수하기 전입니다.

## 정답표 검수 방법

초안의 각 행에서 `human_verdict`(`keep`/`reject`/`normalize`)를 채웁니다. `normalize`로 판정한 행은 `human_normalized_value`도 채웁니다. 이어서 `reviewer`와 `reviewed_at`을 적고 `review_status`를 `APPROVED`로 바꿉니다. 검수를 마친 파일은 `llm_verify_gold_<set>.jsonl` 같은 새 이름으로 저장하세요.

`hint_from_extraction_gold`는 승인 원장의 최종 광고 표현 목록과 문자열을 기계적으로 대조한 참고값입니다. 정답이 아닙니다. 홀드아웃에는 이 값이 없습니다.

## 명령

```bash
S=scripts/llm_verify_cot_experiment.py
# 홀드아웃 실행(조건당 10회, 총 20회)
python $S run --input data/data_evaluation/cot_react/llm_verify/inputs/llm_verify_input_holdout_ocr.jsonl \
  --out-dir data/data_evaluation/cot_react/llm_verify/holdout_ocr_<날짜> --max-calls 20
# 채점(APPROVED 행만 사용. 모든 행이 승인돼야 status=OFFICIAL_ON_REVIEWED_GOLD)
python $S score --run-dir <run_dir> --gold <검수된 정답표.jsonl> --price-in <USD/1M> --price-out <USD/1M>
```
