# 내부 팀원 패키지 사용 경로

개발 자료의 `data/`, `answer_key/`, `evidence/`, `media/`, `schemas/`는 `task_zips/`의 해당 과제 ZIP을 풀었을 때 보입니다. 이 내부 패키지에는 Test ZIP이 별도 `test_only/` 아래에 있습니다.

# AI 활용 안내

## 제작 과정·기술 선택

CP01–CP07의 기존 원본·원장·문서를 재사용했습니다. Python은 JSONL 구조, 스키마, 입력 해시, 중복·분할 누수, 근거 ID, 이미지 좌표·픽셀 해시와 ZIP 무결성처럼 결정 가능한 검사를 담당합니다. Jev와 OpenAI는 과거 단계의 후보 검수 및 불일치 진단 보조로만 사용됐으며 모델 합의는 GOLD의 증거가 아닙니다. 사람은 원문과 공식 근거 및 OCR 전사를 확인합니다. 이번 최종 승인·포장 작업의 외부 API 호출과 신규 데이터 생성은 0입니다. 상세 목적·선택 이유·한계는 `CP01_CP07_METHODS.md`, 기록된 호출·비용은 `API_COSTS.md`를 읽으십시오.

## 데이터 종류와 역할

| 과제 | 행 수 | 허용 목적 |
| --- | ---: | --- |
| Judge Train (기존 승인) | 60 | 학습 기준선 |
| Judge Validation (기존 승인) | 24 | 개발 검증 기준선 |
| Judge Train AI_VERIFIED | 242 | 학습·파인튜닝 |
| Judge Validation AI_VERIFIED | 40 | 개발 검증·비교 |
| Search AI_VERIFIED | 126 | 검색 비교·개발 Hit@K |
| ReAct AI_VERIFIED | 60 | 모의 검색 fixture 비교 |
| NER/RE AI_VERIFIED | 111 | 합성 개체·관계 추출 평가 |
| OCR 사람 검수 | 90 | 원본 이미지 정확도; 89 주 지표 + 1 진단 |

Train/Validation·Search·NER/RE는 기존 CP06-3 합성 자료입니다. Search 근거는 공식 출처 스냅샷이고, ReAct는 `mock_search` fixture로 실제 검색 서비스가 아닙니다. NER/RE는 합성 문장 span/관계 표본이며 별도 공식 출처 파일이 없으므로 실제 문서 추출 성능으로 일반화하지 마십시오. OCR은 기존 PDF에서 같은 페이지·좌표로 렌더링한 이미지이며 원본 픽셀 해시를 보존했습니다.

## 입력·정답 및 운영 스키마

- 추론 입력은 `data/<task>/` 레코드의 `id`, `split`, `model_input` 및 OCR `image`만 사용합니다. 정답 `reference`, `answer_key/`, `evidence/`, 승인 원장을 모델 요청으로 합치지 않습니다.
- 원본 v9 스키마는 `schemas/`에 동봉했습니다. CP07 입력 투영은 운영 요청의 광고·제품·기준일 필드에 대응합니다. Judge 정답은 `decision`, `violationCode`, `additionalViolationCodes`, `evidenceIds`; Search 정답은 `reference.required_evidence_ids`; ReAct 정답은 모의 fixture action·evidence; NER/RE 정답은 `reference.entity_spans` 및 `reference.schema_instance.relationships`; OCR 정답은 `reference_transcription`입니다.
- AI_VERIFIED 평가 수치는 AI 기준과의 proxy 일치일 뿐 사람 GOLD 정확도가 아닙니다. OCR은 사람 확인 전사 대비 OCR 문자오류율이며 법적 판정이 아닙니다.
- 등록 기능성 문구 HOLD 49건, OCR 판독 불가 pending 1건, Test·격리 자료는 이 개발 활용 범위에 없습니다.

평가 산식·실행 예시는 `AI_USE_EVALUATION_GUIDE.md`, 배치별 실제 수정 전후 집계는 `BATCH_QUALITY_HISTORY.md`, 운영 필드 연결은 `OPERATIONAL_SCHEMA_MAPPING.md`에 있습니다. 보호 Test를 학습·파인튜닝·프롬프트 최적화에 사용하거나 외부 AI에 업로드하지 마십시오.
