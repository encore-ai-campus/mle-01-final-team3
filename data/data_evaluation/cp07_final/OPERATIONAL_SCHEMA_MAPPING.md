# 운영 스키마 문서 위치

과제별 `SCHEMA_REFERENCE.json`은 `task_zips/` 내부의 `schemas/SCHEMA_REFERENCE.json`입니다. 해당 과제 ZIP을 풀고 아래 매핑 문서를 따르십시오.

# JSONL 및 운영 스키마 연결

## 일반 입력 투영

| 경로·필드 | 자료형 | 모델 입력 여부 | 운영 매핑 |
| --- | --- | --- | --- |
| `data/<task>/*.jsonl:id` | string | 예 | 요청/예측 연결 키 |
| `split` | string | 예 | Train/Validation 또는 작업 유형 식별 |
| `model_input` | object | 예 | 광고·제품 사실·기준일 입력 본문 |
| `model_input.advertisement` | object | 예 | 광고 문구, 매체/원문 위치 등 task schema 기준 |
| `model_input.product` | object | 예 | 제품명·유형·인정번호·적용 조건; nullable 필드 존재 |
| `model_input.as_of_date` | string | 예 | 기준일 |
| ReAct `initial_observation_evidence_ids` | array[string] | 예 | mock fixture의 최초 검색 관찰 |
| OCR `image` | relative path string | 예 | `media/ocr/<task_id>.png` 원본 광고 크롭 |
| `answer_key/`의 decision·code·reference·transcription | object/string/array | 아니오 | 평가 코드 전용 기대값 |
| `evidence/`의 공식 인용·URL·버전 | object/string | 검색·근거 작업 문맥에서만 | 근거 검색/대조; 정답 파일과 결합 금지 |

## 정답 스키마

- Judge: `decision` string, `violationCode` string|null, `additionalViolationCodes` array[string], `evidenceIds` array[string], `rationale` string. 입력은 별도 파일의 `model_input`.
- Search: `reference.required_evidence_ids` array[string] 및 supporting ID array. `evidence/`에는 공식 근거 행이 ID 기준으로 포함됨.
- ReAct: `reference` object와 `schema_instance`가 아니라 `mock_search` fixture 상태를 사용합니다. 입력에는 최초 관찰 ID만 제공하고 정답의 추가 검색 필요 여부·복구 결과는 별도 `answer_key/`에 둡니다.
- NER/RE: `reference.entity_spans` array[object] 및 `reference.schema_instance.relationships` array[object]. 평가는 객체 exact match micro precision/recall/F1.
- OCR: 입력은 이미지 크롭 path/hash, 정답은 `reference_transcription` string과 고유 `task_id`. `case_id`는 반복될 수 있습니다. 기존 OCR 출력은 baseline 비교 파일에 분리했습니다.
- 기존 승인 Judge 기준선은 legacy camelCase 원본을 데이터 입력과 정답으로 투영했습니다. 정답 파일의 `reviewStatus=APPROVED`를 그대로 유지합니다.

전체 원본 필드·nullable 허용은 `schemas/` 안의 각 `SCHEMA_REFERENCE.json`을 기준으로 하십시오. 운영 API나 내부 DB에 직접 연결하는 코드는 이 패키지에서 실행하지 않습니다.
