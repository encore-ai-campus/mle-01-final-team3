# ner_re 데이터셋 카드

- 행 수: 111 (AI_VERIFIED/사람 검수 111 + 기존 승인 기준선 0)
- 데이터 종류: CP06-3 AI_VERIFIED 합성 후보
- 개발 사용: synthetic_entity_relation_extraction_evaluation
- 입력: data/ner_re/input.jsonl
- 답안: answer_key/ner_re.jsonl; 모델 입력과 분리
- 근거: 이 합성 span/relationship 작업에는 별도 공식 출처 파일이 없습니다. 원문 span은 synthetic input 내부에서만 평가합니다.
- 지표: entity span과 relationship 객체의 exact micro precision/recall/F1을 계산합니다. 합성 입력과 AI 기준 proxy입니다.
- 한계: AI_VERIFIED 자료는 사람 GOLD 아님. Test 최종 성능과 다름.
