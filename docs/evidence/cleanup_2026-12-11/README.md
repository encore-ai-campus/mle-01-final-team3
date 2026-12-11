# 그래프 무결성 남은 문제 정리 (2026-12-11)

## 결론

검사에서 계속 실패로 나오던 두 가지를 정리했다. 이제 로컬 `kgeval`과 팀 Aura `9ce17d97` 모두 `scripts.graph_load_snapshot`의 모든 무결성 검사를 통과한다.

| 대상 | 문제 | 조치 | 결과 |
| --- | --- | --- | --- |
| 로컬 `kgeval` | 위반 유형 시드 노드 2개(코드 `3`, `4-라`)에 추출 로더 속성이 남아 있음 | 남은 로더 속성 14개만 제거, 관계는 그대로 | 시드 덮어쓰기 2 → 0 |
| 팀 Aura | 청크 없는 조항 2개(`4b2f1b9f022f5d8d:B001`, `…:B001:R009`) | 빠진 원문 청크 2개와 문서 연결을 적재 | 청크 없는 조항 2 → 0 |

같은 날 로컬 장애 복구 시험용으로 만든 DB `recoveryclean`, `recoverycrash`도 삭제했다. 결과 파일은 [복구 시험 증빙](../load_recovery_2026-12-11/README.md)에 남아 있다.

## 1. 로컬 `kgeval` 위반 유형 시드 노드

- 원인: 기존 적재 과정에서 추출 로더가 시드 노드 2개에 자기 속성을 덧붙였다. 현재 로더는 시드 노드를 덮어쓰지 않는다.
- 판단 기준: 같은 코드의 Aura 노드(덮어쓰기 0건)와 속성을 비교했다. 두 DB에 공통으로 있는 속성의 값은 모두 같았다. `kgeval`에만 있는 속성 14개는 `load_source`, `entity_id`, `extraction_status`, `review_status`, `identity_scope`, `normalized_value`, `official_id`, `source_code`, `source_chunk_id`, `source_document_id`, `classification_scope`, `defined_by_citation_*` 3개였다.
- 조치: 이 14개 속성만 `REMOVE`했다. 조건은 `in_backend_codes`가 있고 `load_source = 'extraction_loader'`인 코드 `3`, `4-라` 노드다. 노드와 관계는 지우지 않았다.
- 결과: 노드 93,347개, 관계 113,680개, 짝 조항 32쌍이 그대로다. 달라진 지표는 `seed_violation_type_overwrites` 2 → 0 하나다. 증거: [전](kgeval_before.json), [후](kgeval_after.json)

## 2. Aura 청크 없는 조항

- 원인: 조항 인용 로더(`src/graph_loading/provision_references.py`)가 「표시ㆍ광고의 공정화에 관한 법률 시행령」 별표 1(과징금 부과기준)의 인용 "제14조 각 호"를 찾아 `REFERENCES` 관계 6개를 만들었다. 인용한 쪽 조항 노드는 만들었지만, 그 원문 청크는 광고 심의 핵심 추출(`core_20261204`)에 들어 있지 않았다. 규칙 추출이 이 별표 청크에서 개체를 찾지 못했기 때문이다. 그래서 조항은 있는데 원문 청크가 없는 상태가 됐다.
- 판단: 인용 관계 자체는 올바르다. 그래서 조항을 지우지 않고 빠진 청크를 채웠다. 두 청크는 `data/data_chunking/text_chunks.jsonl`에 있다.
- 조치:
  1. `src.data_extraction.pipeline --document-id 4b2f1b9f022f5d8d --rejects <두 청크 ID> --no-llm`으로 두 청크의 추출 레코드를 만들었다([입력](provision_chunks_fix.jsonl)). 개체와 관계는 0개이고, 출처 정보만 있다. LLM은 호출하지 않았다.
  2. 같은 파일로 dry-run을 먼저 돌렸다. 새로 생기는 것은 Chunk 2개와 `HAS_CHUNK` 2개뿐이었다. 새 Chunk 속성은 같은 문서의 기존 청크(`…:A014:I001`)와 같은 형식이다.
  3. `extraction_loader --target aura --confirm-aura --evidence text --fail-on-rejects`로 적재했다. 결과는 2행, 0.4초, 입력 오류·DB 쓰기 실패·끝점 누락 모두 0이었다([실행 결과](aura_load_run.json)).
- 결과: 노드 41,808 → 41,810, 관계 46,681 → 46,683이다. 늘어난 것은 Chunk와 `HAS_CHUNK` 각 2개뿐이다. `provision_without_chunk`는 2 → 0이 됐다. 다른 무결성 지표와 짝 조항 32쌍은 그대로다. 증거: [전](aura_before.json), [후](aura_after.json)

## 남은 점

- 두 청크는 Chunk 노드로만 들어갔다. 별표 표 안의 내용(위반 행위별 과징금 기준)은 개체로 추출되지 않았다. 검색은 청크 ID로 원문을 찾으므로 원문 표시에는 문제가 없다.
- 로컬 `kgeval`의 청크 없는 조항은 0이다(정리 후 스냅샷). 로컬 `core`는 이번에 확인하지 않았다.
- 서비스 적재 배치 크기는 기본값 1,000을 유지하기로 했다. 측정 근거는 [Aura 속도 측정](../aura_load_perf_2026-12-11/README.md)에 있다.
