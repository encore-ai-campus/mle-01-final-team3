# Neo4j 그래프 스키마·평가 기준 v2.0

- 작성일: 2026-12-05
- 대상: 그래프 적재, 검색·추출·모델 평가셋 제작, 심의 연동 담당자
- 상태: 저장소 구현과 2026-12-04 Aura 스냅샷을 대조한 기준 문서
- 갱신(2026-12-06): 조항 인용 `REFERENCES`의 방향·키·속성·추출 제한과 검색 사용 범위, 위반 유형 시드 보완 이력을 반영했다. 아래 12/04 수량표는 당시 스냅샷으로 유지한다.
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

상세한 클래스·식별키·제약조건과 관계별 근거는 [v1.2 §3–7](./Neo4j_그래프_스키마_설계서v1.2.md)에 있다. 단, 위 표의 실제 적재 경로와 §2의 DB별 수량이 v1.2의 축약 경로 및 2026-12-02 검증 상태보다 우선한다. `PROHIBITS`는 사용하지 않으며, `INDICATES_RISK_OF`의 주어를 `ReviewDecision`으로 바꾸지 않는다. `ViolationType`은 `(code, rule_version)` 복합키를 사용하고, 원료명·기능성 인정번호를 단독 유일키로 삼지 않는다.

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

구현: [추출·적재](../src/graph_loading/provision_references.py), [그래프 조회](../src/retrieval/graph_expansion.py), [호 선택](../src/retrieval/legal_reference_v11.py). 검증 범위: [인용 추출 테스트](../tests/test_provision_references.py)·[호 선택 테스트](../tests/test_legal_reference_v11.py). 이 테스트는 DB 없이 규칙을 검사하며 Aura 접속·전체 CQ 성공 증빙을 대신하지 않는다.

12/06 [검색 개선·그래프 정비 기록 §10](./experiments/search_first_stage_diagnosis_2026-12-06.md)에 Aura 인용 관계 38개와 `DEFINED_BY` 64개가 기록됐다. 시드에는 누락된 2-나·4-다·5-가·5-마·5-바·5-사 6개 유형을 보완했다. 이는 12/04 수량표 이후 변경이며 전체 노드·관계 수는 추정하지 않는다. 실시간 수량을 인용하려면 새 스냅샷을 남긴다.

읽기 전용 점검 예시(실행 DB·시각을 결과와 함께 기록):

```cypher
MATCH (a:LegalProvision)-[r:REFERENCES]->(b:LegalProvision)
RETURN count(r) AS references,
       sum(CASE WHEN a.document_id IS NULL OR b.document_id IS NULL
                     OR a.document_id <> b.document_id THEN 1 ELSE 0 END) AS document_issues,
       sum(CASE WHEN a.provision_id = b.provision_id THEN 1 ELSE 0 END) AS self_references;
```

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
| 12/06 관계 규칙 재검증 | `test_provision_references`·`test_legal_reference_v11`·`test_relation_endpoints`·`test_violation_type_seed` 총 46개 통과 | 아래 명령으로 DB 없이 실행했다. 인용·호 선택·관계 방향·시드 규칙 범위이며 전체 E2E 통과는 아니다. |

12/06 재검증: PowerShell에서 `$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'`을 지정한 뒤 `.venv/Scripts/python.exe -m pytest tests/test_provision_references.py tests/test_legal_reference_v11.py tests/test_relation_endpoints.py tests/test_violation_type_seed.py -q`를 실행했다. 최초 시도는 무관한 deepeval 자동 플러그인의 의존 파일 접근 오류로 중단돼, 이 규칙 테스트에 필요 없는 플러그인 자동 로드를 끄고 재실행했다. 결과는 46 passed, 경고 2건(asyncio 설정·pytest 캐시 쓰기 권한)이며 DB나 모델을 호출하지 않았다. 로컬 실행 로그: `tmp/pdfs/schema_verification_20261206.log`.

이 문서는 DB 상태를 실시간으로 동기화하지 않는다. 다음 적재·평가 릴리스에서는 §2의 스냅샷과 §4의 질문별 실행 결과를 함께 갱신한다.

## 6. v1.2에서 바뀐 해석

- 로컬 `kgeval` 구조도와 수량을 **Aura 현황**으로 인용하지 않도록 DB·시각·적재 범위를 분리했다.
- `Product → Ingredient`의 추출 관계와 Neo4j의 `Product → ProductIngredient → Ingredient` 조회 경로를 분리했다.
- `ASSERTS` 방향을 주체 → Evidence로 명시했다.
- `AllowedPhrase`의 로컬 부재와 Aura 노드 존재를 각각 기록하고, 노드 존재가 `ALLOWS` 경로를 보장하지 않음을 명시했다.
- v1.2의 “Aura 적재 미실행”은 2026-12-02 당시 상태로 한정했다. 2026-12-04에는 **핵심 범위 재적재**가 실행됐으며 전수 적재는 여전히 별도 범위다.
- 온톨로지 PDF v1.2의 시드 테스트 실패 기록과 상태 필터 없는 대표 쿼리를 현행 검증 기준으로 사용하지 않는다.
