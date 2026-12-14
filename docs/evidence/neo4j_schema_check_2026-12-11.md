# Neo4j 스키마 정의서 제출 체크리스트 확인 (2026-12-11)

대상은 팀 Aura `9ce17d97`와 저장소의 스키마 정의서 v1.0이다. Aura 조회는 읽기 전용으로 수행했다. 이 기록은 작성자의 기술 확인이며 검토자 승인 기록은 아니다.

| 항목 | 확인 결과 | 상태 |
| --- | --- | --- |
| 관계 카디널리티 | DOCX 관계 표에 14종의 시작당 종료·종료당 시작 연결 수를 작성했다. `CHILD_OF`와 절차 관계 5종은 현행 필수 적재 대상이 아닌 참조 설계다. 로컬 `core`와 Aura의 `PART_OF` 누락 3건을 보완하고 양쪽에서 현행 관계 연결 수를 다시 검사했다. [상세 검토](neo4j_cardinality_review_2026-12-11.md) | 현행 적재 범위 충족 |
| 벡터 차원·색인 | KURE-v1 매니페스트의 `model.dim`은 1024이고 임베더도 1024를 검사한다. 현재 기본 검색 설정은 pgvector다. 선택적 Neo4j 모드는 `scripts/load_neo4j_retrieval_index.py`가 버전별 `Retrieval_<suffix>` 노드에 1024차원 인덱스를 만든다. 이번 Aura 조회에서 VECTOR 인덱스는 0개였다. | 차원 확인, Aura 색인 미적재 |
| Aura PROFILE·지연 시간 | CQ-01·07·12를 각각 PROFILE 1회, 일반 읽기 조회 5회 실행했다. 전후 노드 수는 41,810개로 동일하다. 아래 표와 `cq_profile_aura_2026-12-11.json`에 계획·DB hits·5회 지연 시간을 남겼다. | 대표 3개 측정 완료 |
| 고립 노드 허용 목록 | 2026-12-11 `core`·Aura 고립 노드 416개를 목록과 대조했다. [2026-12-14 1차 AI 판정](orphan_ai_first_pass_2026-12-14.md)은 416행 완료(`ALLOW` 37, `EXCLUDE` 161, `HOLD` 218). 12월 14일 `core`·Aura 재조회에서 양쪽 모두 고립 416개가 목록과 일치했지만 AI 허용 목록 밖은 각각 379개다. | 1차 AI 판정 완료, 허용 목록 밖 0건 미충족 |
| CQ 원문·정답 | 2026-12-09 CQ 실행 기록의 저장 표본 30행에서 참조한 고유 원문 청크 ID 22개는 모두 원본 청크에 존재한다. 직접 인용 대조가 가능한 9건은 공백을 제외한 문구가 원문과 일치했다. 전체 반환 행의 법률적 정답과 `CANDIDATE` 관계는 독립 검수자가 승인하지 않았다. | 표본 원문 확인, 정답 승인 미완료 |

## Aura 대표 CQ 실측

| 질의 | 반환 행 | PROFILE DB hits | 일반 조회 5회 클라이언트 지연 중앙값 |
| --- | ---: | ---: | ---: |
| rcq_01 광고 표현→위반 유형 | 76 | 1,287 | 97.2 ms |
| rcq_07 위반 유형→조항→법령 | 64 | 1,322 | 97.1 ms |
| rcq_12 관계→원문 출처 | 3,036 | 59,837 | 733.2 ms |

각 수치는 이 DB·시점의 5회 관측값이며 안정적인 p95나 부하 환경 성능을 주장하지 않는다. 2026-12-11 Aura 배치 재적재 시간 측정은 CQ 조회 성능과 별개다.

## 고립 노드

| 라벨 | 수 |
| --- | ---: |
| Advertisement | 10 |
| AdvertisementClaim | 85 |
| AllowedPhrase | 16 |
| Case | 11 |
| Company | 6 |
| EnforcementAction | 47 |
| FunctionalClaim | 25 |
| Ingredient | 119 |
| Product | 97 |
| **합계** | **416** |

## 근거

- Aura PROFILE 및 고립 노드 원자료: [cq_profile_aura_2026-12-11.json](cq_profile_aura_2026-12-11.json)
- CQ 저장 표본의 원문 대조: [cq_source_spotcheck_2026-12-11.json](cq_source_spotcheck_2026-12-11.json)
- CQ 실행 범위: [Aura CQ 실행 증빙](../Aura_CQ_실행증빙_2026-12-09.md)
- 검색 차원·선택적 Neo4j 색인: [`embedder.py`](../../src/retrieval/embedder.py), [`load_neo4j_retrieval_index.py`](../../scripts/load_neo4j_retrieval_index.py), [GraphRAG 검색 전환 기록](../GraphRAG_검색_전환_및_근거경로_2026-12-11.md)
- 관계 끝점: [`common.py`](../../src/data_extraction/common.py), [`ingredient_mapping.py`](../../src/graph_loading/ingredient_mapping.py)

## 2026-12-14 고립 노드 2차 대조 갱신

위 표의 고립 노드 행은 1차 AI 판정 시점의 기록이다. [2차 범위 판정과 DB 반영](orphan_second_pass_result_2026-12-14.md) 후 로컬 `core`와 Aura에서 고립 노드가 각각 157개이고, 2차 `ALLOW` 목록 밖은 각각 0개다. 판정표의 `HOLD`도 0개다. **기술적 허용 목록 대조는 완료**했으며, 사람 검수자의 승인 기록과 공식 위반 코드의 법적 정답 확정은 별도다.
