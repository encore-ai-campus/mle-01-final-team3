# Neo4j 그래프 스키마·평가 기준 v2.1

- 작성일: 2026-12-06
- 대상: 그래프 적재, 검색·추출·모델 평가셋 제작, 심의 연동 담당자
- 상태: 저장소 구현과 2026-12-04 Aura 스냅샷을 대조한 기준 문서
- 이전 판: [v1.2](./Neo4j_그래프_스키마_설계서v1.2.md). v1.2의 로컬 측정 수치와 당시 검증 이력은 기록으로만 사용한다.

## 1. 먼저 정할 기준

| 확인하려는 것 | 기준 | 주의 |
| --- | --- | --- |
| 허용 노드·관계·방향 | 이 문서 §3, [`RELATION_ENDPOINTS`](../src/data_extraction/common.py), 실제 [적재 로더](../src/graph_loading/extraction_loader.py) | 추출 단계의 관계 끝점과 적재 그래프의 교차 노드 구조를 구분한다. |
| 현재 Aura에서 조회할 수 있는 근거·경로 | 평가 실행에 사용할 **같은 Aura DB의 읽기 전용 조회 결과**와 고정 스냅샷 | 문서의 설계 관계나 로컬 그래프의 존재만으로 Aura의 존재를 가정하지 않는다. |
| 검색 평가의 필수 정답 근거 | 법령·광고·제품 원본을 사람이 확인한 [골든셋 라벨링 기준 v2](./공통_평가_골든셋_라벨링_기준_v2.md) | Aura 결과나 AI 출력만 복사해 정답으로 확정하지 않는다. 인덱스에 없는 정답은 `HOLD`로 기록한다. |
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

- 로컬 수량 출처: [실제 구조 JSON](./images/graph_structure_kgeval.json), [품질 검증 보고서](./지식추출_그래프_품질검증_보고서_v0.1.md). 라벨별 수를 합산해 전체 노드 수를 재구성하지 않는다. 한 노드에 복수 라벨이 있을 수 있다.
- Aura 수량 출처: [적재 후 스냅샷](../data/data_evaluation/load_runs/graph_load_aura_after_new_loader_20261204.json), [Aura 재적재 기록](./Aura_새_로더_실적재_2026-12-04.md). 이 적재는 광고 심의 핵심 추출 결과 15,017행의 재적재이며, 원료·제품 전수 적재와 `--map-ingredients`는 범위 밖이었다.
- `집계 없음`은 해당 스냅샷의 관계 타입 집계에 항목이 없다는 뜻이다. 향후 적재 가능성을 부정하지 않는다. `AllowedPhrase`는 로컬 측정 그래프에는 없지만 Aura 스냅샷에는 있다.
- 팀원이 Aura에서 직접 조회한 값이 위 스냅샷과 일치하면 **그 Aura 범위의 수량 확인**이다. 로컬 `kgeval`의 관계 전체가 Aura에 적재됐다는 확인은 아니다.

### 평가 전 Aura 범위 확인용 Cypher

### Aura 적재 범위의 해석

2026-12-04 Aura 실행은 전체 원천 데이터나 모든 원료·제품의 전수 적재가 아니다. 광고 심의 핵심 추출 결과 15,017행을 기존 그래프에 `MERGE`로 재적재한 실행이며, `--map-ingredients`는 사용하지 않았다. 따라서 표의 Aura 노드·관계 수는 해당 시점 DB의 전체 관측 수량이지, 이번 실행에서 새로 적재된 수량이나 전수 적재 완료 수량이 아니다. 실행 전후 수량이 같다는 것은 멱등 재적재와 무결성 검증 결과를 뜻한다.

`REFERS_TO`는 로더의 별도 원료 매핑 단계에서 생성되는 그래프 확장 관계다. 이번 Aura 실행에서는 그 단계가 범위 밖이므로 관계가 없을 수 있으며, 이는 관계 정의나 로더 구현의 부재를 의미하지 않는다. `AllowedPhrase` 노드가 존재하는 경우에도 `ALLOWS` 관계의 존재가 자동으로 보장되는 것은 아니다.

### 추출 스키마와 실제 적재 관계의 대응

추출 스키마의 `EVIDENCE_FROM`은 추출 단계의 의미상 관계이고, 현재 Neo4j 로더가 실제로 만드는 출처 경로는 `Evidence -[:CITES]-> Chunk <-[:HAS_CHUNK]- Document`이다. 근거 대상과 주체는 각각 `Evidence -[:OBJECT]-> 객체`와 `주체 -[:ASSERTS]-> Evidence`로 연결된다.

`ReviewRun`, `ReviewDecision`, `LegalReview`, `FollowUpTask`는 추출 스키마의 도메인 모델에는 정의되어 있지만, 현재 로더에서는 백엔드 원장 소유이므로 Neo4j에 적재하지 않는다. 해당 노드와 관계가 Aura에 존재한다고 단정하려면 백엔드 원장 또는 Aura 읽기 전용 조회 결과를 별도로 확인해야 한다.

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
| 근거 추적 | 추출 결과의 출처 필드 | `(주체)-[:ASSERTS]->(Evidence)-[:OBJECT]->(객체)`, `Evidence -[:CITES]-> Chunk <-[:HAS_CHUNK]- Document` | `ASSERTS`의 시작점은 **Evidence가 아니라 도메인 주체**다. |

상세한 클래스·식별키·제약조건과 관계별 근거는 [v1.2 §3–7](./Neo4j_그래프_스키마_설계서v1.2.md)에 있다. 단, 위 표의 실제 적재 경로와 §2의 DB별 수량이 v1.2의 축약 경로 및 2026-12-02 검증 상태보다 우선한다. `PROHIBITS`는 사용하지 않으며, `INDICATES_RISK_OF`의 주어를 `ReviewDecision`으로 바꾸지 않는다. `ViolationType`은 `(code, rule_version)` 복합키를 사용하고, 원료명·기능성 인정번호를 단독 유일키로 삼지 않는다.

## 4. CQ와 평가셋 작성 규칙

1. **질문별 실행 가능성 확인:** [실데이터 CQ 쿼리](../data/ontology_validation/ontology_cypher/real_data/)를 Aura의 평가 DB에서 실행한다. 파일 존재나 로컬 PASS 기록만으로 Aura PASS라고 적지 않는다.
2. **제품 원료 질문 분리:** [RCQ-05](../data/ontology_validation/ontology_cypher/real_data/rcq_05_product_ingredients.cypher)는 `Product → ProductIngredient`와 업체를 조회한다. 표준 원료·기능성까지 필요하면 [RCQ-13](../data/ontology_validation/ontology_cypher/real_data/rcq_13_product_functional_multihop.cypher)의 `REFERS_TO` 경로가 해당 DB에서 실제 반환되는지 확인한다.
3. **법적 근거 구분:** [RCQ-01](../data/ontology_validation/ontology_cypher/real_data/rcq_01_claim_violation.cypher)의 `INDICATES_RISK_OF`는 위험 후보를 반환한다. `CANDIDATE`·`UNVERIFIED`를 확정 법적 근거로 채점하지 않는다. 조회 쿼리에서 관계·Evidence 상태를 명시적으로 검사하고 원문 조항을 검수한다.
4. **출처 역추적:** [RCQ-12](../data/ontology_validation/ontology_cypher/real_data/rcq_12_provenance_trace.cypher)처럼 주체 → Evidence → Chunk → Document를 따라간다. 근거가 없는 관계는 확정 정답으로 승인하지 않는다.
5. **누락 처리:** 원문상 정답이지만 Aura나 검색 인덱스에 아직 없으면 `HOLD` 또는 별도 커버리지 결손으로 기록한다. 조회 실패를 곧바로 법적으로 부적합/적합 또는 관계 부재의 골든 라벨로 바꾸지 않는다.
6. **스냅샷 고정:** 평가 파일과 manifest에 `database=9ce17d97`, 스냅샷 파일·시각, 입력 해시 또는 데이터 릴리스, 사용한 쿼리, `asOfDate`·정책 버전, 검수자를 기록한다. DB가 바뀌면 재실행·재검수한다.

## 5. 검증 상태와 남은 범위

| 검증 항목 | 2026-12-05 기준 근거 | 해석 |
| --- | --- | --- |
| 관계 방향·시드 코드 테스트 | `tests/test_relation_endpoints.py`, `tests/test_violation_type_seed.py`의 관련 테스트 41건 통과 | 코드·시드의 해당 단위 테스트 결과다. Aura의 모든 CQ 통과를 뜻하지 않는다. |
| Aura 핵심 범위 재적재 | [2026-12-04 실행·전후 비교](./Aura_새_로더_실적재_2026-12-04.md) | 노드 36,444·관계 36,837 유지. 원료·제품 전수 적재 검증은 아니다. |
| Aura 개체·관계 중복 및 출처 정합성 | [적재 중복·정합성 검증](./적재_중복_정합성_검증_2026-12-04.md) | 고정된 핵심 입력 15,017행의 재적재 검증이다. 다른 입력 범위로 일반화하지 않는다. |
| 로컬 CQ | [v1.2 §8](./Neo4j_그래프_스키마_설계서v1.2.md) | 로컬 `kgeval` 및 픽스처 결과다. Aura 평가셋의 실행 증거로 대체하지 않는다. |

이 문서는 DB 상태를 실시간으로 동기화하지 않는다. 다음 적재·평가 릴리스에서는 §2의 스냅샷과 §4의 질문별 실행 결과를 함께 갱신한다.

## 6. v1.2에서 바뀐 해석

- 로컬 `kgeval` 구조도와 수량을 **Aura 현황**으로 인용하지 않도록 DB·시각·적재 범위를 분리했다.
- `Product → Ingredient`의 추출 관계와 Neo4j의 `Product → ProductIngredient → Ingredient` 조회 경로를 분리했다.
- `ASSERTS` 방향을 주체 → Evidence로 명시했다.
- `AllowedPhrase`의 로컬 부재와 Aura 노드 존재를 각각 기록하고, 노드 존재가 `ALLOWS` 경로를 보장하지 않음을 명시했다.
- v1.2의 “Aura 적재 미실행”은 2026-12-02 당시 상태로 한정했다. 2026-12-04에는 **핵심 범위 재적재**가 실행됐으며 전수 적재는 여전히 별도 범위다.
- 온톨로지 PDF v1.2의 시드 테스트 실패 기록과 상태 필터 없는 대표 쿼리를 현행 검증 기준으로 사용하지 않는다.
