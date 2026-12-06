# 저장소 반영 기록 (CP07 최종 팀 데이터셋)

- 원본: `AdGuard_CP07_FINAL_TEAM_DATASETS.zip` (SHA-256 `468702c2c9d354988798ba871c2aa8dbfffe0cb2bd798968e1cc71062d46d7a9`), 2026-12-06 반영
- **`test_only/CP07_FINAL_TEST_ONLY.zip`(고정 Test 40건)은 넣지 않았습니다.** 최종 모델·프롬프트 확정 후 원본 ZIP에서 사람이 직접 한 번만 평가합니다. `.gitignore`에 `test_only/` 경로를 막아 두었습니다.
- 동봉 `SHA256SUMS.txt`로 Test를 뺀 22개 파일을 검사했고 모두 일치했습니다 (`grep -v test_only SHA256SUMS.txt | sha256sum -c -`).
- `task_zips/`는 원본 그대로(해시 검사용), `tasks/<과제명>/`은 같은 ZIP을 푼 결과입니다. 내용은 수정하지 않았습니다.

먼저 읽을 문서: `README.md` → `AI_GUIDE.md` → `CP07_AI_USE_SCOPE.md` → `EVALUATION_GUIDE.md`.

알려진 사용상 주의 (2026-12-06 확인):
- `tasks/CP07_team_react_AI_VERIFIED/answer_key/react.jsonl`의 `more_search_candidate`가 60건 중 58건 null이라, 동봉 `cp07_evaluate_predictions.py --task react`는 2건만 채점합니다. `action_before_supplementary`·`post_search_expected`로 채점하려면 별도 집계가 필요합니다.
- ReAct 입력의 `initial_observation_evidence_ids`는 모두 비어 있고, 최초·보완 관찰 ID는 `answer_key/`에만 있습니다.
- 동봉 평가 스크립트는 판정의 `evidenceIds`(근거 인용)를 채점하지 않습니다.
- AI_VERIFIED 정답은 proxy이며 사람 GOLD가 아닙니다.
