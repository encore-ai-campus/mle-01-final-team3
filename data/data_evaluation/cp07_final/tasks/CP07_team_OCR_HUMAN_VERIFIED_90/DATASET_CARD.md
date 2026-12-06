# ocr 데이터셋 카드

- 행 수: 90 (AI_VERIFIED/사람 검수 90 + 기존 승인 기준선 0)
- 데이터 종류: 기존 사람 확인 실제 PDF 이미지와 전사
- 개발 사용: 원본 이미지 기반 OCR 정확도 개발 평가
- 입력: data/ocr/accuracy_input.jsonl, data/ocr/diagnostic_input.jsonl
- 답안: answer_key/ocr_accuracy.jsonl, answer_key/ocr_diagnostic.jsonl; 모델 입력과 분리
- 근거: OCR 원본 PDF 크롭 이미지와 기존 사람 확인 전사를 별도 파일로 제공합니다.
- 지표: CER은 사람 확인 전사와 예측 문자열의 문자 편집거리/정답 길이입니다. 주 집계 89행만 사용하며 diagnostic 입력 1행은 별도 표시합니다.
- 한계: AI_VERIFIED 자료는 사람 GOLD 아님. Test 최종 성능과 다름.
