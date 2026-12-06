# CP07 승인 개발 데이터셋 카드

| 데이터 | 수량 | 자료 성격 | 개발 용도 |
| --- | ---: | --- | --- |
| Judge Train (기존 승인) | 60 | 학습 기준선 |
| Judge Validation (기존 승인) | 24 | 개발 검증 기준선 |
| Judge Train AI_VERIFIED | 242 | 학습·파인튜닝 |
| Judge Validation AI_VERIFIED | 40 | 개발 검증·비교 |
| Search AI_VERIFIED | 126 | 검색 비교·개발 Hit@K |
| ReAct AI_VERIFIED | 60 | 모의 검색 fixture 비교 |
| NER/RE AI_VERIFIED | 111 | 합성 개체·관계 추출 평가 |
| OCR 사람 검수 | 90 | 원본 이미지 정확도; 89 주 지표 + 1 진단 |

총 753행(기존 승인 Judge 84 + 사용자 승인 개발 행 669)입니다. AI_VERIFIED 579행은 모두 개발용 오버레이로만 허용했고 원래 `NOT_APPROVED`, `NOT_AUTHORIZED`, `golden=false` 및 사용 플래그를 수정하지 않았습니다. OCR 90행은 원래 사람 검수·포함 상태 그대로이며 AI 보조 1행은 주 OCR 지표에서 분리했습니다.

모델 입력, 정답, 공식 근거, OCR 이미지, 권한 원장을 서로 분리했습니다. 입력·답안 ID 매핑 검사와 출처 해시를 동봉했습니다. Test 40건은 최종 평가 전용 별도 ZIP에만 있고 이 AI 활용 ZIP에는 Test 원문·정답·격리 후보가 없습니다. 신규 Test 후보 승격은 0입니다.

한계: AI_VERIFIED 성능은 proxy 합의이고 정답 정확도는 아닙니다. ReAct는 mock-search fixture, NER/RE는 합성 데이터입니다. OCR 검수는 기존 사람 검수 자료이며 AI 보조 1행은 진단 전용입니다. 법률 해석·운영 적합성 보증 자료가 아닙니다.
