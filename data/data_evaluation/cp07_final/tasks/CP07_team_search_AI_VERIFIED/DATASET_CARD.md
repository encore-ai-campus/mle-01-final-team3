# search 데이터셋 카드

- 행 수: 126 (AI_VERIFIED/사람 검수 126 + 기존 승인 기준선 0)
- 데이터 종류: CP06-3 AI_VERIFIED 합성 후보
- 개발 사용: development_search_evaluation, development_Hit_at_K_comparison
- 입력: data/search/input.jsonl
- 답안: answer_key/search.jsonl; 모델 입력과 분리
- 근거: 공식 근거는 `evidence/search_official.jsonl`에 있습니다.
- 지표: Hit@K는 상위 K 근거에 필수 evidence ID가 하나 이상 포함된 행 비율입니다. AI_VERIFIED 기준 proxy입니다.
- 한계: AI_VERIFIED 자료는 사람 GOLD 아님. Test 최종 성능과 다름.
