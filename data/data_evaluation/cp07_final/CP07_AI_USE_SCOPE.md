# CP07 개발 사용 범위 및 사용자 승인

## 수량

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
| **개발 데이터 합계** | **753** | 기존 승인 기준선 84 + 사용자 승인 669 |

사용자 승인 오버레이는 `development_authorizations/DEVELOPMENT_USE_APPROVALS.jsonl`에 저장했습니다. 이 원장은 각 입력 해시, 원본 행·ZIP 해시, 과제별 사용 범위 및 원래 상태값을 연결합니다. 원본 데이터, 원래 사용 플래그, 검수 이력, GOLD 및 운영 승인 상태는 수정하지 않았습니다. 이 권한은 개발 목적에 한정되며 GOLD·운영·상용 승인을 의미하지 않습니다.

AI_VERIFIED 579건은 전부 합성 후보입니다. OCR 90건은 기존 사람 검수 결과를 보존하고, 이미지 크롭 90/90의 원본 픽셀 해시를 확인했습니다. `ai_assisted=true`인 OCR 1건은 진단용이며 주 문자오류율 계산은 나머지 89건입니다. 판독 불가 pending 1건은 제외했습니다.

고정 Test 40건은 일반 AI 활용 ZIP에서 완전히 분리했습니다. 내부 팀 ZIP에서만 입력·정답이 분리된 `test_only/CP07_FINAL_TEST_ONLY.zip`로 제공합니다. 최종 모델 확정 후 평가에만 사용하고 학습·파인튜닝·프롬프트 최적화·검색 색인에 사용하지 않으며 외부 AI/API에 올리지 않습니다. 신규 Test 승격 0건입니다.

검사 결과: 중복 입력 0건, Test ID·그룹 중복 0건, Test 광고 원문 완전 일치 0건, Judge 학습·검증 간 ID·그룹·입력 중복 각각 0/0/0건입니다. 공식 근거 ID 누락 0건입니다. 실제 모델 성능 평가는 실행하지 않았습니다.
