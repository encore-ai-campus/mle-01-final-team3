# Neo4j 그래프 스키마·평가 기준 v2.1

- 작성일: 2026-12-06
- 대상: 그래프 적재, 검색·추출·모델 평가셋 제작, 심의 연동 담당자
- 상태: 저장소 구현과 2026-12-04 Aura 스냅샷을 대조한 기준 문서
- 갱신(2026-12-14): 스키마 보완 체크리스트 5개 항목 완료. 상태와 근거는 [§5.1](#51-스키마-보완-체크리스트-완료-상태-2026-12-14)에 정리했다.
- 통합 이력: v1.2·v1.3의 상세 설계와 로컬 검증은 부록에 보존했다. v2.0의 `REFERENCES` 규칙·재검증 기록은 본문에 반영했다. 시점별 수치와 상태를 현재 Aura 현황으로 읽지 않는다.

## 1. 먼저 정할 기준

| 확인하려는 것 | 기준 | 주의 |
| --- | --- | --- |
| 허용 노드·관계·방향 | 이 문서 §3, [`RELATION_ENDPOINTS`](../../src/data_extraction/common.py), 실제 [적재 로더](../../src/graph_loading/extraction_loader.py) | 추출 단계의 관계 끝점과 적재 그래프의 교차 노드 구조를 구분한다. |
| 현재 Aura에서 조회할 수 있는 근거·경로 | 평가 실행에 사용할 **같은 Aura DB의 읽기 전용 조회 결과**와 고정 스냅샷 | 문서의 설계 관계나 로컬 그래프의 존재만으로 Aura의 존재를 가정하지 않는다. |
| 검색 평가의 필수 정답 근거 | 법령·광고·제품 원본을 사람이 확인한 [골든셋 라벨링 기준 v2](../평가/공통_평가_골든셋_라벨링_기준_v2.md) | Aura 결과나 AI 출력만 복사해 정답으로 확정하지 않는다. 인덱스에 없는 정답은 `HOLD`로 기록한다. |
| 추출 평가의 정답 관계 | 입력 원문·구조화 레코드가 직접 뒷받침하는 주어·관계·목적어 | 그래프에 없다는 이유로 원문상의 참 관계를 거짓으로 라벨링하지 않는다. |
| 모델 판정 평가 | 기준일에 적용되는 원문 규정과 독립 검수 라벨 | 과거 처분 사례나 그래프의 위험 후보를 현 광고의 확정 위반으로 취급하지 않는다. |

**Aura 기준 평가셋은 유효하다.** 이 경우 평가의 이름과 결과에 `대상 DB/스냅샷 기준의 검색·조회 성능`이라고 적는다. 온톨로지의 완전성이나 법적 판정의 정답률을 같은 숫자로 보고하지 않는다. 평가 레코드에는 DB 식별자, 스냅샷 시각, 질의 또는 입력, Cypher/검색 버전, 반환된 `document_id`·`chunk_id`·`provision_id`, 원문 인용, 기준일, 검수 상태를 남긴다. 적재 또는 청킹이 바뀌면 같은 평가셋의 청크 매핑과 조회 가능성을 다시 확인한다.

## 2. 측정 그래프와 Aura는 서로 다른 집합

다음 숫자는 **2026-12-04에 저장한 Aura 스냅샷**과 **2026-12-02 로컬 `kgeval` 구조 JSON**의 기록이다. 현재 실시간 Aura 수치라고 읽지 않는다. 다른 시점의 값을 비교할 때에는 DB와 측정 시각을 함께 표기한다.

| 항목 | 로컬 `kgeval` (2026-12-02) | 팀 Aura `9ce17d97` (2026-12-04) |
| --- | ---: | ---: |
| 전체 노드 | 51,618 | 36,444 |
| 전체 관계 | 90,443 | 36,837 |
| `Evidence` | 21,745 | 753 |
| `Chunk` | 10,369 | 14,964 |
| `ProductIngredient` | 6,597 | 3 |
| `Ingredient` | 1,391 | 871 |
| `Product` | 904 | 105 |
| `AllowedPhrase` | 없음 | 16 |
| `REFERS_TO` | 1,558 | 집계 없음 |
| `CONTAINS` | 6,597 | 3 |
| `DEFINED_BY` | 52 | 52 |

- 로컬 수량 출처: [실제 구조 JSON](../images/graph_structure_kgeval.json), [품질 검증 보고서](지식추출_그래프_품질검증_보고서_v0.1.md). 라벨별 수를 합산해 전체 노드 수를 재구성하지 않는다. 한 노드에 복수 라벨이 있을 수 있다.
- Aura 수량 출처: [적재 후 스냅샷](../../data/data_evaluation/load_runs/graph_load_aura_after_new_loader_20261204.json), [Aura 재적재 기록](Aura_새_로더_실적재_2026-12-04.md). 이 적재는 광고 심의 핵심 추출 결과 15,017행의 재적재이며, 원료·제품 전수 적재와 `--map-ingredients`는 범위 밖이었다.
- `집계 없음`은 해당 스냅샷의 관계 타입 집계에 항목이 없다는 뜻이다. 향후 적재 가능성을 부정하지 않는다. `AllowedPhrase`는 로컬 측정 그래프에는 없지만 Aura 스냅샷에는 있다.
- 팀원이 Aura에서 직접 조회한 값이 위 스냅샷과 일치하면 **그 Aura 범위의 수량 확인**이다. 로컬 `kgeval`의 관계 전체가 Aura에 적재됐다는 확인은 아니다.

### Aura 적재 범위의 해석

2026-12-04 Aura 실행은 전체 원천 데이터나 모든 원료·제품의 전수 적재가 아니다. 광고 심의 핵심 추출 결과 15,017행을 기존 그래프에 `MERGE`로 재적재한 실행이며, `--map-ingredients`는 사용하지 않았다. 따라서 표의 Aura 노드·관계 수는 해당 시점 DB의 전체 관측 수량이지, 이번 실행에서 새로 적재된 수량이나 전수 적재 완료 수량이 아니다. 실행 전후 수량이 같다는 것은 멱등 재적재와 무결성 검증 결과를 뜻한다.

`REFERS_TO`는 로더의 별도 원료 매핑 단계에서 생성되는 그래프 확장 관계다. 이번 Aura 실행에서는 그 단계가 범위 밖이므로 관계가 없을 수 있으며, 이는 관계 정의나 로더 구현의 부재를 의미하지 않는다. `AllowedPhrase` 노드가 존재하는 경우에도 `ALLOWS` 관계의 존재가 자동으로 보장되는 것은 아니다.

### 추출 스키마와 실제 적재 관계의 대응

추출 스키마의 `EVIDENCE_FROM`은 추출 단계의 의미상 관계이고, 현재 Neo4j 로더가 실제로 만드는 출처 경로는 `Evidence -[:CITES]-> Chunk <-[:HAS_CHUNK]- Document`이다. 근거 대상과 주체는 각각 `Evidence -[:OBJECT]-> 객체`와 `주체 -[:ASSERTS]-> Evidence`로 연결된다.

`ReviewRun`, `ReviewDecision`, `LegalReview`, `FollowUpTask`는 추출 스키마의 도메인 모델에는 정의되어 있지만, 현재 로더에서는 백엔드 원장 소유이므로 Neo4j에 적재하지 않는다. 해당 노드와 관계가 Aura에 존재한다고 단정하려면 백엔드 원장 또는 Aura 읽기 전용 조회 결과를 별도로 확인해야 한다.

### 평가 전 Aura 범위 확인용 Cypher

아래 쿼리를 **평가 대상 DB를 선택한 뒤 읽기 전용으로** 실행하고, 실행 시각과 결과를 평가 manifest에 기록한다. 관계별 방향은 §3의 정의와 대조한다.

```cypher
MATCH (n) RETURN count(n) AS nodes;
```

```cypher
MATCH ()-[r]->() RETURN type(r) AS relation, count(r) AS rows ORDER BY relation;
```

```cypher
MATCH (p:Product)-[c:CONTAINS]->(pi:ProductIngredient)
OPTIONAL MATCH (pi)-[m:REFERS_TO]->(i:Ingredient)
RETURN count(DISTINCT p) AS products_with_occurrences,
       count(DISTINCT pi) AS ingredient_occurrences,
       count(m) AS standard_ingredient_links;
```

## 3. 관계 모델: 추출 결과와 적재 그래프 구분

| 사실·관계 | 추출 스키마/코드 | Neo4j 적재·조회 경로 | 평가 시 처리 |
| --- | --- | --- | --- |
| 제품의 원료 | `Product -[:CONTAINS]-> Ingredient` (`common.py`) | `Product -[:CONTAINS]-> ProductIngredient` | 원재료 **표기/행**까지는 `CONTAINS`로 확인한다. |
| 원재료 표기와 표준 원료 | 추출 술어가 아닌 로더의 규칙 매핑 | `ProductIngredient -[:REFERS_TO]-> Ingredient` | 매핑 상태와 출처를 확인한다. 없으면 표준 원료·기능성 경로를 정답 경로로 요구하지 않는다. |
| 인정 기능성 | `Ingredient -[:HAS_CLAIM]-> FunctionalClaim` | 동일 | 원료 식별과 기능성 원문을 각각 확인한다. |
| 허용 문구 | `FunctionalClaim -[:ALLOWS]-> AllowedPhrase` | 검증된 연결이 있을 때만 | `AllowedPhrase` **노드 존재**와 `ALLOWS` **관계 존재**를 구분한다. |
| 광고 표현의 위험 후보 | `AdvertisementClaim -[:INDICATES_RISK_OF]-> ViolationType` | 동일 | 위험 후보이며 확정 심의 판정이 아니다. |
| 승인된 심의 판단 | `ReviewDecision -[:DETERMINES]-> ViolationType` | 백엔드 원장 참조 모델 | Aura에 실제 적재된 경로인지 조회 후 사용한다. |
| 위반 코드의 조항 | `ViolationType -[:DEFINED_BY]-> LegalProvision -[:PART_OF]-> LegalDocument` | 동일 | 조항 ID, 문서 버전, 시행일, 원문을 대조한다. |
| 같은 문서 조항 간 인용 | 추출 JSON의 술어가 아닌 전용 규칙 로더 `provision_references.py` | `LegalProvision -[:REFERENCES]-> LegalProvision` | 인용한 조항 → 인용된 조항의 호. 검색 근거 확장이며 위반 확정 관계가 아니다. §3.1 참조. |
| 근거 추적 | 추출 결과의 출처 필드 | `(주체)-[:ASSERTS]->(Evidence)-[:OBJECT]->(객체)`, `Evidence -[:CITES]-> Chunk <-[:HAS_CHUNK]- Document` | `ASSERTS`의 시작점은 **Evidence가 아니라 도메인 주체**다. |

상세한 클래스·식별키·제약조건과 관계별 근거는 [부록 A의 §3–7](#3-공통-노드근거-모델)에 보존했다. 단, 위 표의 실제 적재 경로와 §2의 DB별 수량이 v1.2의 축약 경로 및 2026-12-02 검증 상태보다 우선한다. `PROHIBITS`는 사용하지 않으며, `INDICATES_RISK_OF`의 주어를 `ReviewDecision`으로 바꾸지 않는다. `ViolationType`은 `(code, rule_version)` 복합키를 사용하고, 원료명·기능성 인정번호를 단독 유일키로 삼지 않는다.

### 3.1 조항 인용 관계 `REFERENCES` (2026-12-06 반영)

| 항목 | 현행 구현 |
| --- | --- |
| 방향·카디널리티 | 인용한 `LegalProvision` → 같은 문서에서 인용된 `LegalProvision`의 호. 한 조항에서 여러 호를 참조할 수 있는 N:M 관계다. |
| 식별키 | 양쪽 노드의 `provision_id = chunk_id`. `MERGE` 기준은 출발 노드·관계 타입·도착 노드 조합이다. |
| 관계 속성 | `citation`(예: `제2조 각 호`), `rule_version=provision-references-v1`, `load_source=provision_references`. |
| 추출 범위 | `data/data_parsing/law/` 청크의 `제N조(의M) 각 호` 표현. `document_id`가 같은 문서의 호 청크만 연결한다. 다른 법령명 또는 `법 제N조` 인용, 목적지 호가 없는 경우, 자기 참조는 제외한다. 목 청크로 직접 연결하지 않는다. |
| 없는 노드 | `MERGE`로 생성하며 `source_chunk_id`, `document_id`, `source_document_id`, `load_source`는 `ON CREATE`에서만 기록한다. 기존 속성을 덮어쓰지 않는다. |
| 검색 사용 | 선택 실행 전략 `guarded_v11` 및 이를 확장한 `guarded_v12`가 인용된 조항 중 최대 1개를 추가한다. 기본 `guarded_v8`에는 이 인용 확장을 적용하지 않는다. 그래프 장애 시 이 확장만 생략한다. |
| 시행령 제2조 호 선택 | 날짜·기한은 제2호, 유전자변형은 제3호, 이력추적은 제4호, 나머지는 제1호를 우선한다. 운영 분류가 지원하지 않는 축산물 인증 제5호는 선택하지 않는다. 일반 법적 적용성 판단 규칙으로 확장 해석하지 않는다. |
| 원문 근거 | `provision_id`·`source_chunk_id`로 원문과 문서를 확인한다. 이 전용 로더는 `Evidence` 노드를 만들지 않으므로 `REFERENCES`가 `Evidence → CITES` 경로를 갖는다고 가정하지 않는다. |

구현: [추출·적재](../../src/graph_loading/provision_references.py), [그래프 조회](../../src/retrieval/graph_expansion.py), [호 선택](../../src/retrieval/legal_reference_v11.py). 검증 범위: [인용 추출 테스트](../../tests/test_provision_references.py)·[호 선택 테스트](../../tests/test_legal_reference_v11.py). 이 테스트는 DB 없이 규칙을 검사하며 Aura 접속·전체 CQ 성공 증빙을 대신하지 않는다.

12/06 [검색 개선·그래프 정비 기록 §10](../experiments/최초검색_누락진단_1_2단계_2026-12-06.md)에 Aura 인용 관계 38개와 `DEFINED_BY` 64개가 기록됐다. 시드에는 누락된 2-나·4-다·5-가·5-마·5-바·5-사 6개 유형을 보완했다. 이는 12/04 수량표 이후 변경이며 전체 노드·관계 수는 추정하지 않는다. 실시간 수량을 인용하려면 새 스냅샷을 남긴다.

읽기 전용 점검 예시(실행 DB·시각을 결과와 함께 기록):

```cypher
MATCH (a:LegalProvision)-[r:REFERENCES]->(b:LegalProvision)
RETURN count(r) AS references,
       sum(CASE WHEN a.document_id IS NULL OR b.document_id IS NULL
                     OR a.document_id <> b.document_id THEN 1 ELSE 0 END) AS document_issues,
       sum(CASE WHEN a.provision_id = b.provision_id THEN 1 ELSE 0 END) AS self_references;
```

## 4. CQ와 평가셋 작성 규칙

1. **질문별 실행 가능성 확인:** [실데이터 CQ 쿼리](../../data/ontology_validation/ontology_cypher/real_data)를 Aura의 평가 DB에서 실행한다. 파일 존재나 로컬 PASS 기록만으로 Aura PASS라고 적지 않는다.
2. **제품 원료 질문 분리:** [RCQ-05](../../data/ontology_validation/ontology_cypher/real_data/rcq_05_product_ingredients.cypher)는 `Product → ProductIngredient`와 업체를 조회한다. 표준 원료·기능성까지 필요하면 [RCQ-13](../../data/ontology_validation/ontology_cypher/real_data/rcq_13_product_functional_multihop.cypher)의 `REFERS_TO` 경로가 해당 DB에서 실제 반환되는지 확인한다.
3. **법적 근거 구분:** [RCQ-01](../../data/ontology_validation/ontology_cypher/real_data/rcq_01_claim_violation.cypher)의 `INDICATES_RISK_OF`는 위험 후보를 반환한다. `CANDIDATE`·`UNVERIFIED`를 확정 법적 근거로 채점하지 않는다. 조회 쿼리에서 관계·Evidence 상태를 명시적으로 검사하고 원문 조항을 검수한다.
4. **출처 역추적:** [RCQ-12](../../data/ontology_validation/ontology_cypher/real_data/rcq_12_provenance_trace.cypher)처럼 주체 → Evidence → Chunk → Document를 따라간다. 근거가 없는 관계는 확정 정답으로 승인하지 않는다.
5. **누락 처리:** 원문상 정답이지만 Aura나 검색 인덱스에 아직 없으면 `HOLD` 또는 별도 커버리지 결손으로 기록한다. 조회 실패를 곧바로 법적으로 부적합/적합 또는 관계 부재의 골든 라벨로 바꾸지 않는다.
6. **스냅샷 고정:** 평가 파일과 manifest에 `database=9ce17d97`, 스냅샷 파일·시각, 입력 해시 또는 데이터 릴리스, 사용한 쿼리, `asOfDate`·정책 버전, 검수자를 기록한다. DB가 바뀌면 재실행·재검수한다.

## 5. 검증 상태와 남은 범위

| 검증 항목 | 2026-12-05 기준 근거 | 해석 |
| --- | --- | --- |
| 관계 방향·시드 코드 테스트 | `tests/test_relation_endpoints.py`, `tests/test_violation_type_seed.py`의 관련 테스트 41건 통과 | 코드·시드의 해당 단위 테스트 결과다. Aura의 모든 CQ 통과를 뜻하지 않는다. |
| Aura 핵심 범위 재적재 | [2026-12-04 실행·전후 비교](Aura_새_로더_실적재_2026-12-04.md) | 노드 36,444·관계 36,837 유지. 원료·제품 전수 적재 검증은 아니다. |
| Aura 개체·관계 중복 및 출처 정합성 | [적재 중복·정합성 검증](적재_중복_정합성_검증_2026-12-04.md) | 고정된 핵심 입력 15,017행의 재적재 검증이다. 다른 입력 범위로 일반화하지 않는다. |
| 로컬 CQ | [부록 A §8](#8-neo4j-실행-검증-상태) | 로컬 `kgeval` 및 픽스처 결과다. Aura 평가셋의 실행 증거로 대체하지 않는다. |

| 12/06 관계 규칙 재검증 | `test_provision_references`·`test_legal_reference_v11`·`test_relation_endpoints`·`test_violation_type_seed` 총 46개 통과 | 아래 명령으로 DB 없이 실행했다. 인용·호 선택·관계 방향·시드 규칙 범위이며 전체 E2E 통과는 아니다. |

12/06 재검증: PowerShell에서 `$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'`을 지정한 뒤 `.venv/Scripts/python.exe -m pytest tests/test_provision_references.py tests/test_legal_reference_v11.py tests/test_relation_endpoints.py tests/test_violation_type_seed.py -q`를 실행했다. 최초 시도는 무관한 deepeval 자동 플러그인의 의존 파일 접근 오류로 중단돼, 이 규칙 테스트에 필요 없는 플러그인 자동 로드를 끄고 재실행했다. 결과는 46 passed, 경고 2건(asyncio 설정·pytest 캐시 쓰기 권한)이며 DB나 모델을 호출하지 않았다. 로컬 실행 로그: `tmp/pdfs/schema_verification_20261206.log`.

이 문서는 DB 상태를 실시간으로 동기화하지 않는다. 다음 적재·평가 릴리스에서는 §2의 스냅샷과 §4의 질문별 실행 결과를 함께 갱신한다.

### 5.1 스키마 보완 체크리스트 완료 상태 (2026-12-14)

대상은 로컬 `core`와 팀 Aura `9ce17d97`이다. 수치는 표에 적은 날짜의 관측값이며 실시간 현황이 아니다.

| 항목 | 상태 | 결과 | 근거 |
| --- | --- | --- | --- |
| 1. 관계 카디널리티 명시 | 완료 | 현행 적재 관계 14종의 시작당·종료당 연결 수를 명시하고 `core`·Aura에서 검사했다. `CHILD_OF`와 절차 관계 5종은 현행 필수 적재 대상이 아닌 참조 설계로 구분했다. 누락된 `PART_OF` 3건을 보완했다. | [카디널리티 검토](../evidence/Neo4j_관계_카디널리티_검토_2026-12-11.md) |
| 2. 벡터 인덱스 차원 확정 | 완료 | KURE-v1 1024차원·코사인으로 확정했다. 기본 벡터 검색은 pgvector이며, 선택적 Neo4j 모드는 버전별 `Retrieval_<suffix>` 노드에 1024차원 인덱스를 만든다. 2026-12-11 조회 시 Aura VECTOR 인덱스는 0개였다. | [스키마 점검](../evidence/Neo4j_스키마_정의서_점검_2026-12-11.md) |
| 3. Aura PROFILE·지연 시간 측정 | 완료 | 대표 CQ 3개를 PROFILE 1회·일반 조회 5회 실행했다. 클라이언트 지연 중앙값 CQ01 97.2ms, CQ07 97.1ms, CQ12 733.2ms(2026-12-11). 부하 환경 성능이나 p95를 뜻하지 않는다. | [스키마 점검](../evidence/Neo4j_스키마_정의서_점검_2026-12-11.md) |
| 4. 고립 노드 허용 목록 대조 | 완료 | 고립 노드 416개를 판정했다. `EXCLUDE` 259개는 백업 후 `core`·Aura에서 정리했고, `ALLOW` 157개는 사람 승인을 받았다. 두 DB 모두 `HOLD` 0개, 허용 목록 밖 고립 노드 0개다. 재적재 시에는 로더 `--entity-exclusions`로 제외 개체가 다시 생기지 않게 한다. | [2차 판정·승인](../evidence/고립노드_2차_판정_DB반영_2026-12-14.md), [판정 기준](../evidence/고립노드_라벨별_판정기준_2026-12-14.md) |
| 5. CQ 결과의 원문·정답 검수 | 완료 | 실데이터 CQ 10개 결과 전체의 출처 청크 6,649개를 원문과 대조했다. 후보 관계 133건은 AI 판정 후 사람 승인을 받았다. 오답 항목(법령 오연결 근거 3개, 인정 기능성이 아닌 원료-기능성 연결 3개와 관련 개체 5개)은 백업 후 `core`·Aura에서 정리했다. CQ05·05b·07 조회 파일도 수정했다. | [CQ 검수 보고서](../evidence/Aura_CQ_원문정답_검수_2026-12-14.md) |

- 4·5번의 승인은 검수 기록이다. 그래프의 관계 `status`는 CANDIDATE 그대로이며, 승인을 이유로 CONFIRMED로 올리지 않았다.
- `ALLOW`는 독립 노드로 보존한다는 결정이며 개체 내용이나 법적 판단의 진실성을 확정하지 않는다.
- CQ03의 문자열 비교와 CQ12의 합성 표기(`원료 → 대상`)는 조회 방식의 특성이며 법적 정답 판정이 아니다.
- 법령 오연결의 원인인 인용 파서는 수정했다. 기존 추출 입력으로 재적재하면 해당 근거 3개가 다시 생기므로, 재적재 전에 추출을 다시 실행한다.

## 6. v1.2에서 바뀐 해석

- 로컬 `kgeval` 구조도와 수량을 **Aura 현황**으로 인용하지 않도록 DB·시각·적재 범위를 분리했다.
- `Product → Ingredient`의 추출 관계와 Neo4j의 `Product → ProductIngredient → Ingredient` 조회 경로를 분리했다.
- `ASSERTS` 방향을 주체 → Evidence로 명시했다.
- `AllowedPhrase`의 로컬 부재와 Aura 노드 존재를 각각 기록하고, 노드 존재가 `ALLOWS` 경로를 보장하지 않음을 명시했다.
- v1.2의 “Aura 적재 미실행”은 2026-12-02 당시 상태로 한정했다. 2026-12-04에는 **핵심 범위 재적재**가 실행됐으며 전수 적재는 여전히 별도 범위다.
- 온톨로지 PDF v1.2의 시드 테스트 실패 기록과 상태 필터 없는 대표 쿼리를 현행 검증 기준으로 사용하지 않는다.

## 부록 A. v1.2·v1.3 상세 설계와 로컬 검증 기록

아래 내용은 v1.2 본문을 계승한 v1.3의 상세 설계(2026-12-02 로컬 `kgeval` 기준)다. 두 판의 본문 차이는 없으며, v1.3의 상단 상태 표기만 2026-12-04 Aura 적재 완료로 바뀌었다. 그 표기는 전체 원천·원료·제품의 전수 적재를 뜻하지 않는다. **현재 관계 해석과 Aura 범위에는 위 본문 §2–3을 우선 적용한다.** 아래의 수량, CQ 결과, 미검증 항목과 Neo4j 벡터 색인 결정은 당시 기록이다. 이후 변경은 [GraphRAG 검색 전환](../검색/GraphRAG_검색_전환_및_근거경로_2026-12-11.md) 등 날짜별 문서에서 확인한다.

### 1. 설계 원칙

1. `document_id`, `chunk_id`, `parent_id` 계층과 `PRDLST_REPORT_NO`, `LCNS_NO` 조인은 원본 키로 확인되는 관계로만 적재한다.
2. 광고 표현–위반 유형–법령 조항, 원재료–기능성–제품 등의 의미 관계는 원문 추출·검증 후에만 적재한다. 공출현·문자열 유사성은 확정 근거가 아니다.
3. 모든 의미 엣지는 `Evidence`를 통해 `source_chunk_id`, 원문 인용, 검증 상태를 보존한다.
4. 확정되지 않은 키에는 uniqueness constraint를 걸지 않는다.
5. 온톨로지 v1.1 명칭을 우선한다. v0.1 초안의 후보 명칭은 별칭 또는 마이그레이션 대상으로만 취급한다.

### 2. 데이터 검증 결과와 예외

| 항목 | 확인 결과 | 스키마 반영 |
|---|---|---|
| v2 청크 품질 | 2,256,998 chunks, 453 documents, duplicate `chunk_id` 0, invalid reference 0, empty text 0, ID rewrite 512 | v2 본체 완전 수신 후 재검증 |
| 문서–청크 계층 | `document_id`, `chunk_id`, `parent_id` 제공 | `Document-[:HAS_CHUNK]->Chunk`, `Chunk-[:CHILD_OF]->Chunk` |
| C002–I1250 | `PRDLST_REPORT_NO` 공통 1,087,872건, 한쪽만 존재 175건 | `MATCHED`, `C002_ONLY`, `I1250_ONLY` 상태 저장 |
| 제품–업체 | `PRDLST_REPORT_NO` 제품 키, `LCNS_NO` 업체 연결 필드 | 키 일치분만 `MANUFACTURES` |
| 식품원료 | 공식 고유키 확인 불가 | 원료명 단독 uniqueness 금지 |
| 위반사례 | `;;` 중복 존재 | 단독 키 금지, 사건 수와 청크 수 분리 |
| 기능성 인정 | 인정번호 중복 가능 | 인정번호 단독 uniqueness 금지 |

### 3. 공통 노드·근거 모델

| 라벨 | 식별키 | 주요 속성 | 원본 필드/근거 | 확정 여부 |
|---|---|---|---|---|
| `Document` | `document_id` | `title`, `version`, `source_path`, `status` | `document_registry.csv`, 청크 메타데이터 | 확정 |
| `Chunk` | `chunk_id` | `document_id`, `parent_id`, `chunk_type`, `text`, `source_page`, `source_span`, `article`, `paragraph`, `item`, `subitem` | v2 `structured_chunks`, `chunk_schema.json` | 확정(본체 재검증 필요) |
| `Evidence` | `evidence_id` | `predicate`, `source_chunk_id`, `quote`, `polarity`, `confidence`, `verification_status`, `verified_by`, `verified_at` | 원문 청크와 추출·검증 로그 | 설계 확정, 데이터 미확정 |
| `LegalProvision` | `provision_id` = `document_id:chunk_id`(청크 ID가 이미 `document_id:`로 시작하므로 청크 ID 그대로. 예: `7d237411cc7cb62e:A008:P001:I005`) | 조문 위치, 제목, 시행일, 원문, `citation_key`(`법령명\|조\|조의\|항\|호\|목`, 인용 매칭용·버전 무관) | 법령·고시 청크 | 확정 |
| `Product` | 내부 `product_id`; `PRDLST_REPORT_NO` 보존 | `name`, `product_category`, `legal_product_type`, `report_no` | C002/I1250/I0030 원본 필드 | 조건부 확정 |
| `Company` | 내부 `company_id`; `LCNS_NO` 보존 | `name`, `business_type`, `license_no` | 제품 `LCNS_NO`, `BSSH_NM` | 조건부 확정 |
| `Ingredient` | 내부 `ingredient_id`(공식키 확정 전 임시키) | `name`, `surface_name`, `ingredient_type`, `ingredient_code`, `normalization_status` | 원재료 필드, 식품원료 데이터 | 원료명 단독키 금지 |
| `ProductIngredient` | `(product_id, ingredient_occurrence_id)` | `raw_name`, `amount`, `unit`, `sequence`, `source_chunk_id` | C002 원재료 행/문구 | 확정(공식 원료 ID와 별개) |
| `FunctionalClaim` | 내부 `claim_id` 복합키 | `claim_text`, `recognition_no`, `raw_material`, 유효기간 | `PRIMARY_FNCLTY`, 인정 자료 | 인정번호 단독키 금지 |
| `AllowedPhrase` | 내부 `allowed_phrase_id` | `phrase_text`, `conditions`, 유효기간 | 기능성 표시·광고 규정 및 원문 청크 | 원문 대조 후 |
| `Advertisement` | `advertisement_id` (백엔드 광고는 `review_id` 값 `revw_NNN`, 평가 샘플 `AD-EVAL-…`, CQ 픽스처 `AD-TEST-…`) | `text`, `product_category`, 제목, `review_id`, `ad_source`, `sample_id` | 백엔드 `reviews`, 평가 샘플 | 백엔드 원장 참조 |
| `AdvertisementClaim` | 내부 `claim_id` | `text`, `start_offset`, `end_offset`, `extraction_method` | 광고 원문 추출 | 검증 후 확정 |
| `ViolationType` | 코드 + 버전 | `code`, `name`, `rule_version` | 백엔드 허용 코드표, 법령 근거 | 코드표 대조 필요 |
| `ReviewDecision` | `(review_id, version)` | `decision`, `stage`, `reviewed_text`, `findings` | 백엔드 `reports` | 백엔드 원장 참조 |
| `Case` | 검증된 복합 내부키 | 원본 사건 속성 | 위반사례 자료 | 원본키 미확정 |
| `EnforcementAction` | 검증된 원본 처분키 | `action_type`, `authority`, `issued_at`, `period`, `case_no` | 행정처분 원본 | 원본키 미확정 |
| `LegalReview` | `legal_review_id` | `result`, `reviewer_role`, `reviewed_at`, `comment` | 백엔드 법무 검토 | 참조 모델 |
| `FollowUpTask` | `task_id` | `task_type`, `status`, `assignee_role`, `due_at`, `completed_at` | 백엔드 후속 업무 | 참조 모델 |

#### 원본 키 관계와 생성 관계

| 시작 → 관계 → 도착 | 식별 근거/방향 | 주요 속성 | 상태 |
|---|---|---|---|
| `Document -[:HAS_CHUNK]-> Chunk` | `Chunk.document_id = Document.document_id` | `source_system`, `load_version` | 확정 |
| `Chunk -[:CHILD_OF]-> Chunk` | 자식 `parent_id = 부모.chunk_id` | `hierarchy_level` | 확정 |
| `Product -[:SAME_REPORT_NO]-> Product` | 동일 `PRDLST_REPORT_NO` | `join_status`, 좌·우 자료원 | 확정 |
| `Company -[:MANUFACTURES]-> Product` | `Company.LCNS_NO = Product.LCNS_NO` | `role`, `join_status`, `source_field` | 키 일치분 확정 |
| `Product -[:CONTAINS]-> ProductIngredient` | 제품 원본의 원재료 행/문구(온톨로지 `Product→Ingredient`를 교차 노드로 구현, 온톨로지 권장안) | `sequence`, `amount`, `source_chunk_id` | 확정(적재 로더 구현) |
| `ProductIngredient -[:REFERS_TO]-> Ingredient` | 원재료 문구를 표준 원료에 매핑(그래프 확장 관계, 추출 술어 아님) | `mapping_status`, `source_chunk_id`, `verification_status` | 원료 마스터 한 건에만 규칙 일치할 때만 생성(`status=CANDIDATE`, `verification_status=RULE_MATCHED`, 검수 대상). 애매·불일치는 생성 금지, 검토 보고서로(2026-12-02, `ingredient_mapping.py`) |
| `Ingredient -[:HAS_CLAIM]-> FunctionalClaim` | 기능성 문구·인정자료 대조 | `recognition_no`, `source_chunk_id` | 검증 후 |
| `FunctionalClaim -[:ALLOWS]-> AllowedPhrase` | 허용 원문·조건 대조 | 조건, 유효기간, `evidence_id` | 검증 후 |
| `Advertisement -[:HAS_CLAIM]-> AdvertisementClaim` | 광고 원문 추출 | offset, `source_chunk_id` | 검증 후 |
| `Product -[:ADVERTISED_AS]-> Advertisement` | 광고가 대상 제품을 명시(방향: 제품 → 광고) | `source_chunk_id`, `verification_status` | 검증 후 |
| `AdvertisementClaim -[:INDICATES_RISK_OF]-> ViolationType` | finding·원문·코드표 일치 | `evidence_id`, confidence | 검증 후 |
| `ReviewDecision -[:DETERMINES]-> ViolationType` | 승인된 내부 판단 | `evidence_id`, reviewer/status | 검수 후 |
| `Advertisement -[:REVIEWED_AS]-> ReviewDecision` | 광고의 버전별 심의 판단(백엔드 `reviews`, `reports`) | `review_id`, `version`, `stage` | 참조 모델 |
| `ReviewDecision -[:ANALYZES]-> AdvertisementClaim` | 해당 판단이 분석한 표현(백엔드 보고서의 finding) | `source_chunk_id`, `finding_id` | 참조 모델 |
| `ReviewRun -[:PRODUCES]-> ReviewDecision` | 한 실행이 만든 판단(1:1) | `run_id` | 참조 모델 |
| `ReviewDecision -[:HAS_LEGAL_REVIEW]-> LegalReview` | 판단에 대한 법무 검토 이력 | `legal_review_id`, `reviewed_at` | 참조 모델 |
| `LegalReview -[:REQUIRES_FOLLOW_UP]-> FollowUpTask` | 법무 검토가 요청한 수정·확인 업무 | `task_id`, `status` | 참조 모델 |
| `ReviewDecision -[:GENERATES_TASK]-> FollowUpTask` | 판단이 만든 내부 후속 업무(재심의·문구 수정) | `task_id`, `task_type` | 참조 모델 |
| `ViolationType -[:DEFINED_BY]-> LegalProvision` | 적용 조항 원문 확인 | `evidence_id`, 조건, 시행일 | 검증 후 |
| `LegalProvision -[:PART_OF]-> LegalDocument` | 조항과 법령 버전 연결 | effective dates | 원본 문서 확인 |
| `EnforcementAction -[:ISSUED_FOR]-> Company` 또는 `Advertisement` | 처분 원본의 대상 업체(광고 ID가 원자료에 있을 때만 광고) | `source_chunk_id` | 업체는 확정(구조화 필드) |
| `Case`·`EnforcementAction -[:CONTAINS_EXPRESSION]-> AdvertisementClaim` | 사례·처분 원문에 표현 명시 | quote, locator, `source_chunk_id` | 원문 확인 후 |
| `Case`·`EnforcementAction -[:CLASSIFIED_AS]-> ViolationType` | 사례에 분류 명시 | classification_source, `evidence_id` | 추정 금지 |
| `Case`·`EnforcementAction -[:GROUNDED_IN]-> LegalProvision` | 사례·처분에 조항 명시 | locator, effective date | 모호하면 보류 |

#### 3.3 Evidence 관련 엣지

| 시작 → 관계 → 끝 | 식별키·관계 방향 | 주요 속성 | 원본 필드 또는 근거 | 확정 여부 |
|---|---|---|---|---|
| 도메인 주체 `-[:ASSERTS]->` `Evidence` | `evidence_id`로 주장과 근거 연결 | `predicate`, `assertion_type`, `confidence`, `review_status` | 추출·검증 트리플 | 설계 확정, 데이터 검증 후 |
| `Evidence -[:OBJECT]->` 도메인 객체 | Evidence의 `subject_id/object_id` | `object_class`, `object_id` | S-P-O 매핑 | 설계 확정, 데이터 검증 후 |
| `Evidence -[:CITES]->` `Chunk` | `Evidence.source_chunk_id = Chunk.chunk_id` | `source_chunk_id`, `quote`, `locator`, `source_span` | v2 청크 | 확정 |
| `Evidence -[:EVIDENCE_FROM]->` `LegalProvision` 또는 `LegalDocument` | 검증된 `provision_id` | `effective_from`, `effective_to`, `locator` | 온톨로지 v1.1 법령 근거 예시 | 원문 확인 후 |
| `ReviewDecision -[:SUPPORTED_BY]->` `Evidence` | `decision_id`·`evidence_id` | `rationale`, `model_version`, `review_status` | 백엔드 finding의 sources | 참조 모델, 검증 후 |

`Evidence-CITES->Chunk`는 원문 추적을 위한 확정 구조이고, 나머지 의미·판단 엣지는 실제 인용문과 검수 상태가 있을 때만 `CONFIRMED`로 올린다. `source_chunk_id`가 없거나 인용문이 주장과 일치하지 않으면 엣지를 생성하지 않고 `UNVERIFIED`로 남긴다.

관계 상태는 `CONFIRMED`, `CANDIDATE`, `REJECTED`, `UNVERIFIED` 중 하나다. `CANDIDATE`와 `UNVERIFIED`는 법적 근거 탐색 결과에 포함하지 않는다.

```text
(subject)-[:ASSERTS {evidence_id}]->(Evidence)
(Evidence)-[:OBJECT]->(object)
(Evidence)-[:CITES {source_chunk_id}]->(Chunk)
```

#### 3.4 관계 명칭·방향 대조표 (v1.2)

기준은 도메인 온톨로지 설계서 v1.1 §5 '관계 정의 및 카디널리티'이다(온톨로지 §5 추가 규칙: 관계 방향은 주체에서 대상으로 통일). 코드의 단일 기준표는 `src/data_extraction/common.py`의 `RELATION_ENDPOINTS`이고, `tests/test_relation_endpoints.py`가 추출 결과·LLM 필터·적재 로더·CQ 픽스처·CQ Cypher가 이 표를 따르는지 검사한다.

| 관계 | 온톨로지 v1.1 §5 | 이 설계서(그래프) | 추출 코드 | 적재 로더 | CQ 픽스처·Cypher |
|---|---|---|---|---|---|
| MANUFACTURES | Company → Product | 같음 | 같음 | 같음 | 같음 |
| CONTAINS | Product → Ingredient (교차 노드 ProductIngredient 권장) | Product → ProductIngredient | Product → Ingredient(출처 단위) | Product → ProductIngredient | Product → ProductIngredient (v1.2 수정, 이전: → Ingredient) |
| REFERS_TO | — | ProductIngredient → Ingredient (확장) | 추출 안 함 | 적재 로더 `--map-ingredients`가 규칙 매핑으로 생성 | 실데이터 1,558개(kgeval) |
| HAS_CLAIM | Ingredient → FunctionalClaim, Advertisement → AdvertisementClaim | 같음 | 같음(두 쌍만 허용) | 같음 | 같음 |
| ALLOWS | FunctionalClaim → AllowedPhrase | 같음 | 같음 | 같음 | 같음 |
| ADVERTISED_AS | Product → Advertisement | 같음 | 같음 | 같음 | Product → Advertisement (v1.2 수정, 이전: Advertisement → Product) |
| INDICATES_RISK_OF | AdvertisementClaim → ViolationType | 같음 | 같음 | 같음 | 같음 |
| DETERMINES | 승인된 ReviewDecision → ViolationType | 같음 | 같음 | 백엔드 소유라 미적재 | 미사용 |
| DEFINED_BY | ViolationType → LegalProvision | 같음 | 같음 | 같음 | 같음 |
| SUPPORTED_BY | ReviewDecision → Evidence | 같음 | 같음 | 백엔드 소유라 미적재 | 미사용 |
| EVIDENCE_FROM | Evidence → LegalProvision 또는 LegalDocument | 같음 | 같음 | 시드 로더(`load_violation_type_seed_to_neo4j.py`) | Evidence → LegalProvision |
| HAS_LEGAL_REVIEW | ReviewDecision → LegalReview | 같음 | 같음 | 백엔드 소유라 미적재 | 같음 |
| REQUIRES_FOLLOW_UP | LegalReview → FollowUpTask | 같음 | 같음 | 백엔드 소유라 미적재 | 같음 |
| GENERATES_TASK | ReviewDecision → FollowUpTask | 같음 | 같음 | 백엔드 소유라 미적재 | 같음 |
| PART_OF | LegalProvision → LegalDocument | 같음 | 같음 | 같음 | 같음 |
| ISSUED_FOR | EnforcementAction → Advertisement 또는 Company | 같음 | EnforcementAction → Company | 같음 | 미사용 |
| REVIEWED_AS | Advertisement → ReviewDecision | 같음 | 같음 | 백엔드 소유라 미적재 | 미사용 |
| ANALYZES | ReviewDecision → AdvertisementClaim | 같음 | 같음 | 백엔드 소유라 미적재 | 같음 |
| PRODUCES | ReviewRun → ReviewDecision | 같음 | 같음 | 백엔드 소유라 미적재 | 미사용 |
| CONTAINS_EXPRESSION | Case → AdvertisementClaim | Case·EnforcementAction → AdvertisementClaim (확장) | 같음(처분 레코드는 EnforcementAction) | 같음 | 미사용 |
| CLASSIFIED_AS | Case → ViolationType | Case·EnforcementAction → ViolationType (확장) | 같음 | 같음 | 미사용 |
| GROUNDED_IN | Case → LegalProvision | Case·EnforcementAction → LegalProvision (확장) | 같음 | 같음 | 미사용 |
| HAS_CHUNK·CHILD_OF·ASSERTS·OBJECT·CITES | — (출처 추적용 그래프 확장) | §3, §3.3 | 추출 안 함 | 로더가 생성 | 평가 샘플 로더가 생성 |

**확장 관계를 둔 이유.** 식품안전나라 처분 레코드는 '사례'이지만 원본 처분 키가 있어 `EnforcementAction` 노드로 들어간다. 그래서 사례 관계 3종의 주어에 `EnforcementAction`을 허용한다. `REFERS_TO`는 온톨로지가 권장한 `ProductIngredient` 교차 노드를 표준 원료에 잇는 관계이다. `HAS_CHUNK`·`CITES`·`ASSERTS`·`OBJECT`는 출처 추적용이다.

**온톨로지 PDF 안의 불일치(온톨로지 문서 쪽 수정 필요).** 저장소 밖 `MLE_도메인_온톨로지_설계서_v1.1.pdf`의 예시는 §5 관계 정의표와 다르다. 그래프·코드는 §5 정의표를 따르고, 아래 예시는 온톨로지 문서 다음 판에서 고친다.
- §6 트리플 T-LAW-01 `LegalProvision -PROHIBITS-> ViolationType`: §5에 없는 관계이다. 같은 사실은 `ViolationType -DEFINED_BY-> LegalProvision` 하나로 표현한다. 이전 CQ 적재분의 PROHIBITS는 `migrate_schema_v1_1.cypher`가 지운다.
- §8 Cypher 예시 `(decision)-[:INDICATES_RISK_OF]->(violation)`: §5 정의상 주어는 `AdvertisementClaim`이다. 판단이 확정한 유형은 `DETERMINES`로 표현한다. 이전 픽스처의 같은 관계는 `seed_fixture_cleanup.cypher`가 지운다.

#### 3.5 실제 그래프 구조도 (v1.2)

가상 샘플 구조도(`output/ontology_diagram.*`, 2026-11-26)를 대체한다. 아래 구조도는 **실제로 적재한 측정 그래프(로컬 Neo4j `kgeval`, 2026-12-02)**에서 라벨·관계 개수를 직접 세어 그린 것이다(`scripts/export_graph_structure.py`). 관계 이름·방향은 §3.4 대조표(= `common.RELATION_ENDPOINTS`)와 같고, 측정 그래프의 실제 관계 31종(주어·관계·목적어 조합)이 모두 이 표 안에 있다(표 밖 관계 0).

- 실선: 측정 그래프에 실제로 있는 관계(개수 표시)
- 점선: 스키마에는 있으나 측정 그래프에 없는 관계 — 백엔드 원장 참조(심의 4종), 검증 후 생성(`ALLOWS`; `REFERS_TO`는 2026-12-02 규칙 매핑으로 생성되어 실선으로 바뀜), 광고 원문(`Advertisement`, 평가 샘플은 Aura에 따로 적재), 사례집 조항 근거(`Case -GROUNDED_IN->`, 사례집 원문에 조항 표기가 거의 없음)
- `ASSERTS`·`OBJECT`(도메인 노드 ↔ `Evidence`)는 모든 라벨에 걸려 `Evidence` 상자에 합계로 적었다: `(주어)-[:ASSERTS]->(Evidence)-[:OBJECT]->(목적어)`.

![실제 그래프 구조도](../images/graph_structure_kgeval.png)

그림 파일: [`images/graph_structure_kgeval.png`](../images/graph_structure_kgeval.png)(발표용 고해상도), [`.svg`](../images/graph_structure_kgeval.svg), 원본 Mermaid [`.mmd`](../images/graph_structure_kgeval.mmd), 개수 원본 [`.json`](../images/graph_structure_kgeval.json).

```mermaid
flowchart LR
  subgraph G0["규정·근거"]
    ViolationType["ViolationType<br/>위반 유형<br/>29개"]
    LegalProvision["LegalProvision<br/>법령 조항<br/>1,293개"]
    LegalDocument["LegalDocument<br/>법령 문서 버전<br/>36개"]
    Evidence["Evidence<br/>근거<br/>20,174개<br/>ASSERTS 20,126 · OBJECT 20,126"]
    Chunk["Chunk<br/>원문 청크<br/>9,759개"]
    Document["Document<br/>원문 문서<br/>161개"]
  end
  subgraph G1["제품·원료"]
    Company["Company<br/>업체<br/>5,673개"]
    Product["Product<br/>제품<br/>904개"]
    ProductIngredient["ProductIngredient<br/>제품 원재료 행<br/>6,597개"]
    Ingredient["Ingredient<br/>표준·기능성 원료<br/>785개"]
    FunctionalClaim["FunctionalClaim<br/>인정 기능성<br/>542개"]
    AllowedPhrase["AllowedPhrase<br/>허용 문구<br/>(미적재)"]
  end
  subgraph G2["광고·사례"]
    Advertisement["Advertisement<br/>광고<br/>(미적재)"]
    AdvertisementClaim["AdvertisementClaim<br/>광고 표현<br/>507개"]
    EnforcementAction["EnforcementAction<br/>행정처분<br/>5,060개"]
    Case["Case<br/>사례집 사례<br/>98개"]
  end
  subgraph G3["심의(백엔드 원장 참조)"]
    ReviewRun["ReviewRun<br/>심의 실행<br/>(미적재)"]
    ReviewDecision["ReviewDecision<br/>심의 판단<br/>(미적재)"]
    LegalReview["LegalReview<br/>법무 검토<br/>(미적재)"]
    FollowUpTask["FollowUpTask<br/>후속 업무<br/>(미적재)"]
  end
  Company -->|"MANUFACTURES 904"| Product
  Product -->|"CONTAINS 6,597"| ProductIngredient
  ProductIngredient -->|"REFERS_TO 1,558"| Ingredient
  Ingredient -->|"HAS_CLAIM 542"| FunctionalClaim
  FunctionalClaim -.->|ALLOWS| AllowedPhrase
  Product -.->|ADVERTISED_AS| Advertisement
  Advertisement -.->|HAS_CLAIM| AdvertisementClaim
  AdvertisementClaim -->|"INDICATES_RISK_OF 75"| ViolationType
  ViolationType -->|"DEFINED_BY 52"| LegalProvision
  LegalProvision -->|"PART_OF 1,233"| LegalDocument
  EnforcementAction -->|"ISSUED_FOR 5,060"| Company
  EnforcementAction -->|"CONTAINS_EXPRESSION 2"| AdvertisementClaim
  EnforcementAction -->|"CLASSIFIED_AS 1"| ViolationType
  EnforcementAction -->|"GROUNDED_IN 5,224"| LegalProvision
  Case -->|"CONTAINS_EXPRESSION 505"| AdvertisementClaim
  Case -->|"CLASSIFIED_AS 10"| ViolationType
  Case -.->|GROUNDED_IN| LegalProvision
  Evidence -->|"EVIDENCE_FROM 48"| LegalProvision
  Evidence -->|"CITES 20,179"| Chunk
  Document -->|"HAS_CHUNK 9,759"| Chunk
  Advertisement -.->|REVIEWED_AS| ReviewDecision
  ReviewRun -.->|PRODUCES| ReviewDecision
  ReviewDecision -.->|ANALYZES| AdvertisementClaim
  ReviewDecision -.->|DETERMINES| ViolationType
  ReviewDecision -.->|SUPPORTED_BY| Evidence
  ReviewDecision -.->|HAS_LEGAL_REVIEW| LegalReview
  LegalReview -.->|REQUIRES_FOLLOW_UP| FollowUpTask
  ReviewDecision -.->|GENERATES_TASK| FollowUpTask
  classDef missing stroke-dasharray: 4 3,color:#777
  class AllowedPhrase,Advertisement,ReviewRun,ReviewDecision,LegalReview,FollowUpTask missing
```

### 4. 규정 그래프

핵심 경로는 `Advertisement → AdvertisementClaim → ViolationType → LegalProvision → LegalDocument`이다. 제품 확인이 필요한 경우 `Product → Ingredient → FunctionalClaim → AllowedPhrase`를 추가로 탐색한다.

`C002`의 `ETC_RAWMTRL_NM`에 원료명이 있다고 해서 그것이 표준 원료 ID라는 뜻은 아니다. 공식 키가 확인되기 전에는 `surface_name`과 `source_chunk_id`만 보존하고, 원료명 단독 고유 제약이나 자동 병합을 하지 않는다.

### 5. 심의 절차 그래프

절차 정의와 실행 이력을 분리한다. `ReviewProcess`, `ProcessStep`, `ActorRole`, `Condition`, `Outcome`은 절차 그래프에 두고, `Review`, `ReviewRun`, `ReviewDecision`, `LegalReview`, `FollowUpTask`는 백엔드 원장 참조 노드로 복제할지 설계 선택이다. 기본안은 상태·보고서 원문은 백엔드가 소유하고 Neo4j에는 참조 ID와 검색용 요약만 두는 CQ 모델이다.

| 요소 | 식별키·주요 속성 | 방향 | 근거 | 확정 여부 |
|---|---|---|---|---|
| `ReviewProcess` | `process_id`, `version`, `name` | `ProcessStep-[:STEP_OF]->ReviewProcess` | 팀 흐름도, 백엔드 v5.2 | 확정 |
| `ProcessStep` | `step_id`, `stage`, `owner_role`, `input`, `output` | `ProcessStep-[:NEXT {condition}]->ProcessStep` | 흐름도 + API stage | 확정 |
| `ActorRole` | `MARKETING`, `LEGAL`, `ADMIN`, `AI` | `ActorRole-[:RESPONSIBLE_FOR]->ProcessStep` | 흐름도·권한 | 확정 |
| `Condition` | `condition_id`, 표현식 | `ProcessStep-[:GUARDED_BY]->Condition` | allowedActions·상태 전이 | 확정 |
| `Outcome` | `SUITABLE`, `UNSUITABLE`, `PUBLISHED`, `ENDED`, `CANCELED` | `ProcessStep-[:YIELDS]->Outcome` | 백엔드 계약 | 확정 |
| `ReviewRun` | `run_id`, `review_id`, `stage`, `run_status`, `attempt` | `Review-[:HAS_RUN]->ReviewRun` | 백엔드 v5.2 | 참조 모델 |
| `ReviewDecision` | `(review_id, version)`, `decision`, `stage`, `reviewed_text` | `ReviewRun-[:PRODUCES]->ReviewDecision` | 백엔드 `reports` | 참조 모델 |
| `Suggestion` | `run_id`, `text`, `rationale`, `status` | `ReviewRun-[:PRODUCES_SUGGESTION]->Suggestion` | RA_SUGGEST 계약 | 참조 모델 |

최신 흐름은 `MARKETING 등록 → AI_SCREENING → 적합이면 법무 요청 자동 생성 / 부적합이면 RA_SUGGEST 또는 CANCEL → 사용자가 추천 문구 확인 → 사용자가 선택한 경우에만 RA_RECHECK`이다. `RA_SUGGEST`는 판정·보고서를 만들지 않으며 자동 재심의도 아니다. 성공한 `RA_RECHECK`만 같은 Review의 새 보고서 버전을 만든다. 직접 수정은 기존 Review 취소 후 새 Review다. 온톨로지 예시의 ‘자동 재심의’는 채택하지 않는다.

### 6. 키·제약조건·인덱스

아래는 Neo4j 5.x 기준 초안이며 실행 미검증이다. `Ingredient.surface_name`, `DSPSDTLS_SEQ`, `FunctionalClaim.recognition_no`에는 uniqueness를 적용하지 않는다.

```cypher
CREATE CONSTRAINT advertisement_id_unique IF NOT EXISTS FOR (n:Advertisement) REQUIRE n.advertisement_id IS UNIQUE;
CREATE CONSTRAINT document_id_unique IF NOT EXISTS FOR (n:Document) REQUIRE n.document_id IS UNIQUE;
CREATE CONSTRAINT chunk_id_unique IF NOT EXISTS FOR (n:Chunk) REQUIRE n.chunk_id IS UNIQUE;
CREATE CONSTRAINT product_id_unique IF NOT EXISTS FOR (n:Product) REQUIRE n.product_id IS UNIQUE;
CREATE CONSTRAINT process_id_unique IF NOT EXISTS FOR (n:ReviewProcess) REQUIRE n.process_id IS UNIQUE;
CREATE CONSTRAINT step_id_unique IF NOT EXISTS FOR (n:ProcessStep) REQUIRE n.step_id IS UNIQUE;
CREATE INDEX document_source_path IF NOT EXISTS FOR (n:Document) ON (n.source_path);
CREATE INDEX chunk_document_id IF NOT EXISTS FOR (n:Chunk) ON (n.document_id);
CREATE INDEX chunk_parent_id IF NOT EXISTS FOR (n:Chunk) ON (n.parent_id);
CREATE INDEX company_license_no IF NOT EXISTS FOR (n:Company) ON (n.license_no);
CREATE INDEX evidence_source_chunk IF NOT EXISTS FOR (n:Evidence) ON (n.source_chunk_id);
CREATE INDEX violation_code IF NOT EXISTS FOR (n:ViolationType) ON (n.code);
CREATE INDEX review_id IF NOT EXISTS FOR (n:Review) ON (n.review_id);
CREATE INDEX review_run_id IF NOT EXISTS FOR (n:ReviewRun) ON (n.run_id);
```

`LegalProvision`은 원문 조항 청크 하나당 하나이며 문서 버전별로 따로 둔다. 인용(위반유형 코드, 처분 사례의 근거 법령)은 `citation_key`로 조항 색인(`data/data_extraction/legal_provision_index.json`)을 찾아 현행 버전 조항에 연결하고, 원문이 코퍼스에 없는 법의 인용은 조항 노드를 만들지 않는다. CQ 검증 시드(`seed_legal.cypher`)도 같은 색인으로 `provision_id`를 만든다.

`Advertisement`는 `advertisement_id` 하나로 MERGE한다. 백엔드 광고는 `advertisement_id = review_id`이고 `ad_source='backend'`, 백엔드 원장에 없는 평가 샘플은 `advertisement_id = sample_id`(`AD-EVAL-…`), `review_id = null`, `ad_source='evaluation_sample'`이다. 접두어가 달라 서로 충돌하지 않는다. 적재 스크립트(`scripts/load_ad_evaluation_sample_to_neo4j.py`)는 이전 버전이 `sample_id`로 만든 노드에 `advertisement_id`를 채운 뒤 옛 제약 `ad_sample_unique`를 지운다.

`Product.product_id` 유일 제약은 C002/I1250/I0030의 결측·중복 검증이 통과한 경우에만 적용한다. C002–I1250 조인 결과에는 반드시 `MATCHED` 1,087,872건과 `C002_ONLY`/`I1250_ONLY` 합계 175건을 구분 저장한다.

### 7. 적재·조회 Cypher 예시

```cypher
// 원본 키로만 계층을 연결한다. 실행 미검증.
MERGE (d:Document {document_id:$document_id})
  ON CREATE SET d.title=$title, d.source_path=$source_path
MERGE (c:Chunk {chunk_id:$chunk_id})
SET c.document_id=$document_id, c.parent_id=$parent_id, c.text=$text,
    c.chunk_type=$chunk_type, c.source_chunk_id=$source_chunk_id
MERGE (d)-[:HAS_CHUNK]->(c);

MATCH (child:Chunk {chunk_id:$chunk_id}), (parent:Chunk {chunk_id:$parent_id})
WHERE child.parent_id = parent.chunk_id
MERGE (child)-[:CHILD_OF]->(parent);
```

현재 구조화 청크에서 확인한 실제 근거 예시는 다음과 같다.

- `bb51bc2a5017baec:PG001:S002`: 「식품등의 부당한 표시 또는 광고의 내용 기준」 목적 조항.
- `5080265feb5e1e6f:PG002:S020`: 건강기능식품 표시기준 제4조(표시사항).
- 품질 로그의 ID rewrite 예: `41d87c15dc0db197:A014:P001:I005 → 41d87c15dc0db197:A014:I005`. 최종 ID를 적재하고 이전 ID는 이력으로만 보존한다.

```cypher
// 광고 심의 근거 멀티홉. CONFIRMED만 반환. 실행 미검증.
MATCH (a:Advertisement {advertisement_id:$advertisement_id})-[:HAS_CLAIM]->(e:AdvertisementClaim)
      <-[:ANALYZES]-(rd:ReviewDecision)-[:DETERMINES {status:'CONFIRMED'}]->(v:ViolationType)
      -[:DEFINED_BY]->(p:LegalProvision)-[:PART_OF]->(ld:LegalDocument)
MATCH (p)<-[:EVIDENCE_FROM]-(ev:Evidence)-[:CITES]->(c:Chunk)
      <-[:HAS_CHUNK]-(d:Document)
WHERE rd.status = 'CONFIRMED'
RETURN a.advertisement_id, e.text, v.code, v.name, p.provision_id,
       ld.source_id, ev.evidence_id, c.chunk_id AS source_chunk_id,
       c.text AS source_text, ld.title;
```

`EVIDENCE_FROM`은 온톨로지 v1.1 §5대로 `Evidence → LegalProvision`(조항이 확인된 경우)이며, 조항을 모르면 `Evidence → LegalDocument`이다. v1.1 초안의 예시는 Evidence를 `LegalDocument`에 붙였으나, 조항 근거 경로에 맞춰 `LegalProvision`으로 고쳤다.

### 8. Neo4j 실행 검증 상태

> **v1.2 갱신(2026-12-02):** 로컬 Neo4j 2026.10.2 Enterprise에서 실행 검증했다. 측정 DB는 `kgeval`(최신 청크·추출로 새로 적재, 노드 51,618·관계 90,443)이고, 픽스처 CQ는 로컬 `neo4j` DB에서 돌렸다. 수치 원본은 [지식 추출·그래프 품질 검증 보고서 v0.1](지식추출_그래프_품질검증_보고서_v0.1.md) §3.6이다. v1.1 작성 당시(Neo4j 미설치)에는 아래 항목이 모두 미검증이었다.

| 검증 대상 | 상태 | 결과 |
|---|---|---|
| 유일 제약·인덱스 | 검증 완료 | 유일 제약 15개, 인덱스 18개 생성(`SHOW CONSTRAINTS`·`SHOW INDEXES`) |
| 원본 키 계층 적재 | 검증 완료 | `Document -HAS_CHUNK-> Chunk` 100%(9,759 청크) |
| Evidence `source_chunk_id` 추적 | 검증 완료 | `Evidence -CITES-> Chunk` 100%, 도메인 관계·노드 → 원문 Chunk 추적률 100%(위반 유형 시드 근거 포함, 결함 D4 수정) |
| 관계 명칭·방향 | 검증 완료 | 측정 그래프의 관계 31종이 모두 §3.4 대조표 안(§3.5), 방향 위반 0 |
| 픽스처 CQ 10개(스키마 v1.2) | 검증 완료 | 10/10 PASS, PROFILE 계획 [`fixture_cq_profile_plans.md`](../../data/data_evaluation/graph_eval/fixture_cq_profile_plans.md). CQ-07 외에는 가상 데이터 |
| 실데이터 CQ 8개 | 검증 완료 | 8/8 PASS, PROFILE 계획 [`cq_profile_plans.md`](../../data/data_evaluation/graph_eval/cq_profile_plans.md), 서버 지연 중앙값 2~227ms |
| 광고 심의 멀티홉 Cypher | 픽스처로 검증 | 실제 광고 원문은 Aura 평가 샘플에만 있어 `kgeval` 측정 범위 밖 |
| 팀 Aura 운영 DB 전수 적재 | 미실행 | 로더(`extraction_loader.py --target aura --confirm-aura`)는 EXPLAIN만 통과 |

### 9. 미검증·결정 필요 항목

- ~~v2 본체 수신 후 chunk 수·중복·참조·대표 `source_chunk_id` 재검증.~~ 청크는 `data/data_chunking/text_chunks.jsonl` + 레코드 분할본으로 확정했고, 적재 그래프의 `source_chunk_id`가 모두 실제 Chunk로 되찾아진다(§8).
- ~~온톨로지 v1.1 클래스·관계명과의 최종 대조, v0.1 잔여 명칭 제거.~~ v1.2에서 완료(§3.4). 남은 일: 온톨로지 PDF 예시의 PROHIBITS·decision-INDICATES_RISK_OF를 온톨로지 다음 판에서 수정.
- `DSPSDTLS_SEQ` 중복의 사건 식별 규칙 확정. 사례집 청크 수를 사건 수로 사용하지 않음.
- 기능성 인정번호 중복 원인 확인 후 복합키 결정.
- 의미 관계 추출·법무 검수와 `verification_status` 전이 확정.
- 백엔드 `Review`·`ReviewRun`·`Report`·`LegalOpinion` 중복 적재 여부 결정.
- ~~표준 원료 매핑 생성 규칙(D6)~~ 구현 완료(2026-12-02, [품질검증 보고서 §3.8](지식추출_그래프_품질검증_보고서_v0.1.md)). 남은 일: 매핑 1,558건 검수, 애매 160건 해소 규칙, 공식 인정번호가 있는 원재료 처리(D8).
- 팀 Aura 운영 DB 전수 적재와 그곳에서의 CQ 재실행.
- 벡터 인덱스: **Neo4j 벡터 인덱스는 만들지 않는다. 벡터 검색은 pgvector로 한다**(팀 결정 2026-12-02). 임베딩 모델 KURE-v1(1024차원, 코사인)은 [벡터 검색 설계 v0.2](../검색/벡터_검색_설계_v0.2.md)에서 확정했고, pgvector 컬럼은 `vector(1024)`·코사인 거리로 맞춘다. 공유 DB 구성은 [공유DB_GCP_VM_pgvector](../운영/공유DB_GCP_VM_pgvector.md). 그래프와 벡터 검색 결과는 `chunk_id`로 잇는다(`Chunk.chunk_id` 유일 제약). 전체 재색인과 에이전트 연동은 팀원이 GPU 서버에서 진행한다.

## 부록 B. 초안·v1.0·v1.1 결정 이력

초안은 실제 청킹·구조화 데이터 대조 전의 제안이었다. v1.0·v1.1에서 일부 식별자와 관계를 구체화했고, 이후 v1.2·v1.3의 상세 설계와 본문 v2.1의 적재·평가 해석으로 이어졌다. 아래의 과거 상태를 현재 DB의 관측 결과로 인용하지 않는다.

| 초기 제안·미확정 사항 | 이후 반영 및 현행 확인 위치 |
| --- | --- |
| 제품 원료를 `Product -[:CONTAINS]-> Ingredient`로 직접 연결하는 초안 | v1.1에서 원재료 표기 `ProductIngredient`와 표준 `Ingredient`를 분리했다. 실제 적재·조회 경로는 본문 §3을 따른다. |
| 법령 조항과 광고의 식별키가 제안 수준 | v1.1에서 `LegalProvision.provision_id`를 원문 `chunk_id`, `Advertisement.advertisement_id`를 백엔드 `review_id` 또는 평가 샘플 ID로 구체화했다. 상세 키·제약은 부록 A §3·§6을 따른다. |
| 출처 근거를 노드 또는 관계 속성 중 어디에 둘지 미확정 | v1 계열에서 `Evidence`와 `CITES` 경로를 정의했다. 현재 로더의 실제 경로와 추출 스키마의 차이는 본문 §2–3을 따른다. |
| 심의 절차 엔터티를 Neo4j에 어느 범위까지 둘지 미확정 | 업무 원장은 백엔드가 소유한다. `ReviewRun` 등 참조 모델이 Aura에 실제 존재하는지는 본문 §2의 조회 기준으로 확인한다. |
| 청크·관계·CQ가 실제 DB에서 검증되기 전의 설계 상태 | 부록 A §8의 2026-12-02 로컬 검증과 본문 §2·§5의 날짜별 Aura 범위를 구분한다. |
| 초기 벡터 색인·검색 위치 결정 | 부록 A §9의 pgvector 결정은 당시 기록이다. 이후 Neo4j 벡터 색인 선택 경로는 [GraphRAG 전환 기록](../검색/GraphRAG_검색_전환_및_근거경로_2026-12-11.md)을 따른다. |

초안의 미확정 체크리스트와 v1.0·v1.1의 중간 Cypher는 당시 제안 및 검토 경과다. 현행 관계·방향·수량·CQ 판정은 본문과 날짜별 검증 증빙을 기준으로 한다. 이전 전문은 Git 이력에서 확인할 수 있다.
