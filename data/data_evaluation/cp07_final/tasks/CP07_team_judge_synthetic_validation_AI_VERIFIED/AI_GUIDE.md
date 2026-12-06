# judge_validation AI 사용 안내

## 범위

포함 데이터는 64행입니다(CP06-3 AI_VERIFIED 40행, 기존 승인 기준선 24행). 허용 목적은 `development_validation, model_comparison`입니다. `DEVELOPMENT_ONLY` 또는 OCR의 진단 범위는 `development_authorizations/DEVELOPMENT_USE_APPROVALS.jsonl`이 행별로 결정합니다. 이 권한은 GOLD·운영·상용 승인과 다릅니다.

## 데이터 경계

- 입력 파일: `data/judge/validation_input.jsonl`, `data/judge/baseline_validation_input.jsonl`
- 정답 파일: `answer_key/judge_ai_validation.jsonl`, `answer_key/judge_baseline_validation.jsonl`. 정답은 모델 요청에 합치지 않습니다.
- 스키마: `schemas/SCHEMA_REFERENCE.json`에는 실제 포함 파일의 필드·관측 자료형·행 수만 기록했습니다.
- Judge 참조 ID는 `evidence/judge_reference_evidence.jsonl` 및 승인 기준선의 `evidence/approved_baseline_*.jsonl`에서 추적합니다. 출처·검수 이력: `PROVENANCE.json`, `development_authorizations/DEVELOPMENT_USE_APPROVALS.jsonl`; 원본 행 플래그는 변경되지 않았습니다.

## 해석 제한

AI_VERIFIED 점수는 AI 기준 proxy입니다. 오탐률·미탐률은 UNSUITABLE을 양성으로 계산하고, 세부 코드 정확도는 부적합 행의 코드 집합 완전 일치율입니다. AI_VERIFIED 결과는 proxy입니다. 이 결과는 실제 광고에 대한 법률 정확도나 운영 환경 성능을 보증하지 않습니다. 외부 API 호출은 이 ZIP 생성 과정에서 0회였습니다.

전체 구축 과정·배치 개선·기술 선택·비용은 `CP01_CP07_METHODS.md`, `BATCH_QUALITY_HISTORY.md`, `API_COSTS.md`에 있습니다. 이 ZIP에는 보호 Test와 격리 자료가 없습니다.
