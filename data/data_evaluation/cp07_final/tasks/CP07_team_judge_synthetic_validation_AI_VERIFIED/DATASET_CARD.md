# judge_validation 데이터셋 카드

- 행 수: 64 (AI_VERIFIED/사람 검수 40 + 기존 승인 기준선 24)
- 데이터 종류: CP06-3 AI_VERIFIED 합성 후보
- 개발 사용: development_validation, model_comparison
- 입력: data/judge/validation_input.jsonl, data/judge/baseline_validation_input.jsonl
- 답안: answer_key/judge_ai_validation.jsonl, answer_key/judge_baseline_validation.jsonl; 모델 입력과 분리
- 근거: Judge 참조 ID는 `evidence/judge_reference_evidence.jsonl` 및 승인 기준선의 `evidence/approved_baseline_*.jsonl`에서 추적합니다.
- 지표: 오탐률·미탐률은 UNSUITABLE을 양성으로 계산하고, 세부 코드 정확도는 부적합 행의 코드 집합 완전 일치율입니다. AI_VERIFIED 결과는 proxy입니다.
- 한계: AI_VERIFIED 자료는 사람 GOLD 아님. Test 최종 성능과 다름.
