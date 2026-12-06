# ner_re AI 사용 안내

## 범위

포함 데이터는 111행입니다(CP06-3 AI_VERIFIED 111행, 기존 승인 기준선 0행). 허용 목적은 `synthetic_entity_relation_extraction_evaluation`입니다. `DEVELOPMENT_ONLY` 또는 OCR의 진단 범위는 `development_authorizations/DEVELOPMENT_USE_APPROVALS.jsonl`이 행별로 결정합니다. 이 권한은 GOLD·운영·상용 승인과 다릅니다.

## 데이터 경계

- 입력 파일: `data/ner_re/input.jsonl`
- 정답 파일: `answer_key/ner_re.jsonl`. 정답은 모델 요청에 합치지 않습니다.
- 스키마: `schemas/SCHEMA_REFERENCE.json`에는 실제 포함 파일의 필드·관측 자료형·행 수만 기록했습니다.
- 이 합성 span/relationship 작업에는 별도 공식 출처 파일이 없습니다. 원문 span은 synthetic input 내부에서만 평가합니다. 출처·검수 이력: `PROVENANCE.json`, `development_authorizations/DEVELOPMENT_USE_APPROVALS.jsonl`; 원본 행 플래그는 변경되지 않았습니다.

## 해석 제한

AI_VERIFIED 점수는 AI 기준 proxy입니다. entity span과 relationship 객체의 exact micro precision/recall/F1을 계산합니다. 합성 입력과 AI 기준 proxy입니다. 이 결과는 실제 광고에 대한 법률 정확도나 운영 환경 성능을 보증하지 않습니다. 외부 API 호출은 이 ZIP 생성 과정에서 0회였습니다.

전체 구축 과정·배치 개선·기술 선택·비용은 `CP01_CP07_METHODS.md`, `BATCH_QUALITY_HISTORY.md`, `API_COSTS.md`에 있습니다. 이 ZIP에는 보호 Test와 격리 자료가 없습니다.
