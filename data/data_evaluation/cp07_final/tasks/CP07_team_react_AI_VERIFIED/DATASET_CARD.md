# react 데이터셋 카드

- 행 수: 60 (AI_VERIFIED/사람 검수 60 + 기존 승인 기준선 0)
- 데이터 종류: CP06-3 AI_VERIFIED 합성 후보
- 개발 사용: mock_search_fixture_comparison
- 입력: data/react/input.jsonl
- 답안: answer_key/react.jsonl; 모델 입력과 분리
- 근거: 모의 검색 공식 문서 스냅샷은 `evidence/react_official.jsonl`에 있습니다.
- 지표: 추가 검색 필요 fixture의 보충 근거 복구율과 불필요 검색률을 계산합니다. mock-search 결과라 실제 검색 성능이 아닙니다.
- 한계: AI_VERIFIED 자료는 사람 GOLD 아님. Test 최종 성능과 다름.
