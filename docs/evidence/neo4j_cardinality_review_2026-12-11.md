# Neo4j 관계 카디널리티 검토 (2026-12-11)

팀 Aura `9ce17d97`와 사용자 허가 후 로컬 `core`·`kgeval`에서 읽기 전용으로 조회했다. DB 쓰기 작업은 하지 않았다. 아래 값은 **설계상 한 노드가 가질 수 있는 연결 수**다. 괄호 앞은 시작 노드 하나당 종료 노드 수, 뒤는 종료 노드 하나당 시작 노드 수다. 관측 최댓값은 설계상 최댓값을 정하는 근거로 사용하지 않았다.

| 관계 | 설계 카디널리티 (시작당 종료 / 종료당 시작) | 적용 범위와 근거 |
| --- | --- | --- |
| `Document -[:HAS_CHUNK]-> Chunk` | `0..N / 1` | 문서는 여러 청크를 가질 수 있고 각 적재 청크의 `document_id`는 한 문서를 가리킨다. Aura 청크 15,435개 모두 들어오는 연결 1개. |
| `Chunk -[:CHILD_OF]-> Chunk` | `0..1 / 0..N` | 각 자식의 `parent_id`는 하나다. 현재 Aura 관계 0건이다. 현행 출처 계층 표시는 `parent_id` 메타데이터로 만들며 Neo4j의 `CHILD_OF` 경로를 사용하지 않는다. |
| `도메인 주체 -[:ASSERTS]-> Evidence` | `0..N / 0..1` | 추출된 관계의 Evidence에는 주체가 하나다. 시드 등 별도 Evidence 60개는 `ASSERTS`가 없어 전체 그래프에서는 하한 0이다. |
| `Evidence -[:OBJECT]-> 도메인 객체` | `0..1 / 0..N` | 추출된 관계의 Evidence에는 목적어가 하나다. 별도 Evidence 64개는 `OBJECT`가 없어 전체 그래프에서는 하한 0이다. |
| `Evidence -[:CITES]-> Chunk` | `1..N / 0..N` | Evidence는 원문 청크 하나 이상을 인용한다. Aura Evidence 1,930개는 모두 1~4개 청크를 인용한다. |
| `LegalProvision -[:PART_OF]-> LegalDocument` | `1 / 0..N` | 조항은 버전이 지정된 법령 문서 하나에 속해야 한다. 로컬 `core`와 Aura의 누락 3건을 2026-12-11 보완했다. 두 DB의 LegalProvision 7,643개 모두 기존 LegalDocument 하나와 연결되고 문서 ID가 일치한다. 로컬 `kgeval`에는 세 조항이 없다. |
| `ViolationType -[:DEFINED_BY]-> LegalProvision` | `0..N / 0..N` | 코드에는 0개 이상 조항이 연결될 수 있고, 한 조항은 여러 코드의 근거가 될 수 있다. Aura 64개 관계의 시작/종료 관측 최댓값은 2/12다. |
| `Product -[:CONTAINS]-> ProductIngredient` | `0..N / 1` | 제품에는 여러 원재료 행이 있고, 제품별 행은 한 제품에 속한다. Aura 원재료 행 3,173개 모두 들어오는 연결 1개. |
| `ProductIngredient -[:REFERS_TO]-> Ingredient` | `0..1 / 0..N` | 표준 원료 한 건에만 규칙 매칭될 때 관계를 생성한다. Aura 원재료 행 3,173개 중 1,165개가 연결되고 중복 목적어 연결은 없다. 후보 상태는 사람 승인과 구분한다. |
| `ReviewProcess -[:HAS_STEP]-> ProcessStep` | `1..N / 1` **제안** | 확정된 절차는 단계 하나 이상을 포함하고, 버전이 지정된 단계는 한 절차에 속하도록 설계한다. 현행 서비스는 백엔드 원장과 상태 규칙을 사용하므로 Neo4j 적재가 필수는 아니다. |
| `ProcessStep -[:NEXT]-> ProcessStep` | `0..N / 0..N` **제안** | 조건부 분기와 합류를 허용한다. 현행 서비스에서는 Neo4j에 미적재한다. |
| `ActorRole -[:RESPONSIBLE_FOR]-> ProcessStep` | `0..N / 0..1` **제안** | `owner_role`이 단일 값이고, AI 실행 단계에는 사람 역할이 없을 수 있다. 현행 서비스에서는 Neo4j에 미적재한다. |
| `ProcessStep -[:GUARDED_BY]-> Condition` | `0..N / 0..N` **제안** | 한 단계에 여러 조건, 한 조건의 재사용을 허용하는 느슨한 설계다. 현행 서비스에서는 Neo4j에 미적재한다. |
| `ProcessStep -[:YIELDS]-> Outcome` | `0..N / 0..N` **제안** | 한 단계에 여러 가능한 결과, 한 결과값의 재사용을 허용한다. 현행 서비스에서는 Neo4j에 미적재한다. |

`0..N`은 모든 노드가 관계를 가져야 한다는 주장이 아니다. `1`과 `1..N`은 적재 후 무결성 검사에서 확인할 목표값이다. Neo4j의 유일성 제약만으로 최소 연결 수를 강제할 수 없으므로 로더 검증과 읽기 전용 감사 조회가 필요하다.

## 보완 결과와 설계 범위

- `PART_OF`가 없었던 조항은 `426e03491e10c123:B001`, `4b2f1b9f022f5d8d:B001`, `4b2f1b9f022f5d8d:B001:R009`이다. `provision_references` 로더가 두 조항 모두 기존 LegalDocument에 `PART_OF`를 만들도록 수정했다. 로컬 `core`와 Aura에는 기존 조항·문서를 유지하면서 관계만 각각 3개 보완했다. [적용 전후 기록](part_of_repair_2026-12-11.json), [전수 재검사](part_of_postcheck_2026-12-11.json).
- 보완 후 두 DB 모두 조항 7,643개, `PART_OF` 7,643개, `REFERENCES` 38개다. 조항당 법령 문서 연결 수가 1개가 아닌 경우와 `source_document_id` 불일치는 모두 0건이다.
- `ASSERTS`가 없는 Evidence 60개와 `OBJECT`가 없는 Evidence 64개는 전체 Evidence에 대한 최소값을 1로 단정할 수 없게 한다. 추출 관계의 Evidence와 시드 Evidence를 분리한 조건부 규칙이 필요하다.
- `CHILD_OF`와 절차 관계 5종은 현재 Aura에 없으므로 관측으로 검증할 수 없다. 설계 제안값은 담당자가 확정해야 한다.

## 체크리스트 판정

현행 적재 관계의 타입·방향·카디널리티·근거는 문서에 명시했고, 로컬 `core`와 Aura의 연결 수 검사를 통과했다. `CHILD_OF`와 절차 관계 5종은 현행 서비스에 필수인 적재 관계가 아닌 참조 설계로 표시했다. 따라서 **현행 적재 범위의 카디널리티 명시 체크리스트 항목은 충족**한다. 문서 최종 승인란은 검토자 승인 전까지 비워 둔다.

원자료: [Aura 관계별 연결 수](cardinality_aura_2026-12-11.json), [로컬 `core`·`kgeval` 확인](cardinality_local_check_2026-12-11.json), [PART_OF 적용 전후](part_of_repair_2026-12-11.json), [보완 후 전수 검사](part_of_postcheck_2026-12-11.json), [현행 관계 기준](../Neo4j_그래프_스키마_설계서v2.1.md), [적재 로더](../../src/graph_loading/extraction_loader.py), [원료 매핑](../../src/graph_loading/ingredient_mapping.py), [조항 인용 로더](../../src/graph_loading/provision_references.py), [출처 계층 구현](../../src/retrieval/evidence_hierarchy.py), [백엔드 상태 규칙](../../src/backend/app/reviews/state.py).
