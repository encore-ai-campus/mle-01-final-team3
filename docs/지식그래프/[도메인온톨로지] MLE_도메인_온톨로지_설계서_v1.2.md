# MLE 도메인 온톨로지 설계서 v1.2

| 항목 | 내용 |
|---|---|
| 기준일 | 2026-12-02 측정 그래프 및 저장소 구현 기준 |
| 사실상 기준 | [Neo4j 스키마 v1.2 당시 내용](Neo4j_그래프_스키마_설계서v2.1.md#3-공통-노드근거-모델) |
| 구현 기준 | `src/data_extraction/common.py`, `legal_parser.py`, `structured_mapper.py` |
| 검증 기준 | `data/ontology_validation/ontology_cypher/`의 seed·migration·CQ |
| 프로젝트/팀 | 식품 광고 심의 후속조치 및 게시 검증 AI 에이전트 / 3팀 |
| 작성·검토 이력 | 김수민 작성; 윤차주 강사님·민경규 멘토님 검토 대상으로 기재 |
| 문서 상태 | 보완 (양식 문서 기준, 승인 표시 없음) |

## 1. 목적과 원칙

본 온톨로지는 식품·건강기능식품 광고 표현을 제품·원재료·기능성 인정 문구, 위반 유형, 법령 조항과 연결하고 근거를 추적하기 위한 그래프 모델이다. `Review`, `ReviewRun`, `Report`, `LegalSubmission` 등은 백엔드 업무 원장이고, Neo4j에서는 필요한 참조 모델만 사용한다.

대상 사용자는 마케팅 담당자, 법무 담당자, 시스템 관리자다. 식품 유형과 제품·업체·원재료 정보, 기능성 인정·허용 문구, 광고 표현, 위반 유형, 법령·고시 근거, AI 심의와 후속 조치를 다룬다. 법무 담당자가 직접 수행하는 법률적 판단과 광고 문구의 법률 검토 업무는 온톨로지의 범위 밖이다. AI의 적합·부적합 판단은 내부 업무용 라벨이며 법정 심의 결과나 행정기관의 처분을 대체하지 않는다. 운영 시 법령 버전, 판단 근거, 제품·업체 식별자, 개인정보와 접근 권한을 관리한다.

1. `document_id`, `chunk_id`, `parent_id`, `PRDLST_REPORT_NO`, `LCNS_NO` 등 원본 키로 확인되는 관계만 확정한다.
2. 문자열 공출현·유사성만으로 원료, 제품, 법령 조항을 병합하지 않는다.
3. 법령 조항은 문서 버전별로 관리한다. 원문에서 확인되지 않은 조항은 가짜 `LegalProvision`으로 만들지 않는다.
4. 관계 방향은 주어에서 대상으로 통일하며, 허용 조합은 `common.py`의 `RELATION_ENDPOINTS`를 따른다.

## 2. 원천 데이터

원천 데이터는 법령·공공데이터·행정처분·백엔드 업무 원장으로 구분한다. 각 원천의 원문 위치, 버전·시행일, 식별자와 접근 권한을 보존하여 그래프의 주장과 근거를 역추적할 수 있어야 한다.

| 데이터 ID | 원천 데이터·출처 | 그래프에 반영되는 정보 | 품질 점검·권한 |
|---|---|---|---|
| `SRC-01` | 식품 등의 표시·광고에 관한 법률 및 시행령 별표 1 | `LegalDocument`, `LegalProvision`, 위반 유형의 조·항·호·목 근거 | 조문 구조, 시행일, 현행 여부; 국가법령정보센터 등 공개 범위 확인 |
| `SRC-02` | 식품 등의 부당한 표시·광고의 내용 기준 고시 | 법령·고시 문서 버전, 허용·제한 표현, 시행일 | 발령번호, 시행일, 개정 이력; 공공 법령·고시 이용조건 확인 |
| `SRC-03` | 건강기능식품법 및 기능성 원료 인정 정보 | `Ingredient`, `FunctionalClaim`, 선택적 `recognition_no`, 기능성 문구·섭취량·주의사항 | 인정번호 중복, 인정 원문·적용 원료·유효기간; 공공데이터 이용조건 확인 |
| `SRC-04` | 제품·업체 공공데이터 및 식품 원료 데이터 | `Product`, `Company`, `Ingredient`, `MANUFACTURES`, `CONTAINS` | `PRDLST_REPORT_NO`, `LCNS_NO` 누락·중복, 코드 정합성; 공공데이터 이용조건 확인 |
| `SRC-05` | 식품안전나라 등 행정처분 데이터 | `EnforcementAction`, 처분 대상·위반 유형·법령 인용·`GROUNDED_IN` | 처분번호·상세번호 중복, 처분기간, 법령 근거 연결; 공개 범위 확인 |
| `SRC-06` | 백엔드 `reviews`, `review_runs`, `reports`, `legal_submissions` | `Advertisement`, `ReviewRun`, `ReviewDecision`, `LegalReview`, `FollowUpTask` 참조 모델 | 필드 구조, 상태 코드, `violationCode`, 보고서 버전·권한; 내부 접근권한 |
| `SRC-07` | 핵심 용어 통합 정리 문서 | 노드명·관계명·동의어·정의의 기준 | 용어 정의와 키·관계의 일관성; 내부 문서 |

### 2.1 원천별 식별·보존 규칙

- 법령과 고시는 `document_id`, `chunk_id`, `citation_key`, `effective_from`, `effective_to`를 보존한다. 동일 조항이라도 문서 버전이 다르면 별도 `LegalProvision`으로 관리한다.
- 제품·업체는 각각 `PRDLST_REPORT_NO`, `LCNS_NO`를 원본 속성으로 보존한다. 이름만으로 제품·업체를 병합하지 않는다.
- 기능성 인정번호는 `YYYY-N`으로 정규화할 수 있지만 단독 유일키로 사용하지 않는다. 원료·문서·기능성 문구의 출처 범위를 함께 보존한다.
- 광고 원문은 `Advertisement`와 `AdvertisementClaim`으로 분리하고, 표현의 원문 위치·offset·추출 방법을 보존한다.
- 백엔드 보고서의 `findings`에는 문장별 `violationCode`, 근거 `sources`, 참고 사례, 대안 문구가 포함될 수 있으며, 이는 Neo4j의 판단·근거 참조에 사용한다.

## 3. 도메인 용어집

| 용어 | 정의 | 구현·주의 사항 |
|---|---|---|
| 식품등 | 식품, 식품첨가물, 기구, 용기·포장 및 건강기능식품을 포괄하는 상위 개념 | 개별 제품 유형과 구분 |
| 일반식품 | 건강기능식품이 아닌 식품 | 백엔드 제품 유형 `GENERAL_FOOD` |
| 건강기능식품 | 기능성 원료 또는 성분을 사용해 기능성을 표시할 수 있는 식품 | `HEALTH_FUNCTIONAL_FOOD`; 인정 기능성 원문과 대조 |
| 어린이 기호식품 | 어린이가 선호하거나 자주 먹는 식품 중 법령으로 지정된 식품 | `CHILDREN_PREFERRED_FOOD`; 별도 제한 조건 확인 |
| 제품 | 판매·신고 단위의 식품 또는 건강기능식품 | `Product`; `PRDLST_REPORT_NO` 보존 |
| 업체 | 제품의 제조·판매·수입 등 원본에 표시된 사업자 | `Company`; `LCNS_NO` 보존 |
| 원료 / 원재료 | 제품에 사용되거나 기능성 인정 대상이 되는 물질·성분 | `Ingredient`; 표기명만으로 표준 원료를 확정하지 않음 |
| 기능성 인정 | 기능성 원료·성분에 대해 공식 자료가 인정한 기능성 내용 | `FunctionalClaim`; 인정번호는 비유일 속성 |
| 허용 문구 | 인정 기능성과 조건에 따라 공식적으로 사용할 수 있는 표현 | `AllowedPhrase`; 현재 기본 그래프에는 미적재 |
| 광고 | 제품을 대상으로 게시·검토하는 원문 입력 | `Advertisement`; 백엔드 `review_id` 또는 평가 샘플 ID와 연결 |
| 광고 표현 | 광고 원문에서 추출한 문장·구·단어 | `AdvertisementClaim`; 위험 후보와 확정 판정을 구분 |
| 위반 유형 | 광고 표현 또는 행위가 해당할 수 있는 표준 위반 분류 | `ViolationType`; `code + rule_version` |
| 법령 문서 | 법률·시행령·고시 등 특정 버전의 문서 | `LegalDocument`; 시행일과 출처 보존 |
| 법령 조항 | 법령 문서의 조·항·호·목 단위 원문 청크 | `LegalProvision`; `document_id:chunk_id` |
| 근거 | 주장·판단·관계가 어디에서 확인되었는지를 나타내는 인용 정보 | `Evidence`; 인용문·locator·source chunk 보존 |
| 사례 | 위반 사례 원문과 그 분류·표현·법령 근거 | `Case`; 원문에 명시된 경우만 관계 생성 |
| 행정처분 | 행정기관이 처분 원문에 기록한 조치 | `EnforcementAction`; 사례 확장으로 분류 가능 |
| 심의 실행 | AI 심의·추천·재심의 한 번의 실행 기록 | `ReviewRun`; 백엔드 원장 참조 |
| 심의 판단 | 한 실행·버전에 대한 적합/부적합 판단과 근거 | `ReviewDecision`; `DETERMINES`, `SUPPORTED_BY` |
| 법무 검토 | 적합 보고서 이후 법무 담당자가 남기는 검토 상태·의견 | `LegalReview`; 백엔드 `legal_submissions` 참조 |
| 후속 업무 | 법무 검토·심의 결과로 생성되는 업무 | `FollowUpTask`; Neo4j에는 참조 모델로 사용 |
| 원문 청크 | 출처 문서를 검색·인용 가능한 단위로 나눈 텍스트 | `Chunk`; `Document → HAS_CHUNK → Chunk` |
| 검증 상태 | 관계·노드의 근거와 검토 수준 | `source_confirmed`, `system_candidate`, `pending` 등을 구분 |
| 적용 기간 | 법령·고시·허용 문구가 유효한 시간 범위 | `effective_from`, `effective_to` |

## 4. 클래스와 식별 규칙

| 클래스 | 식별키·주요 속성 | 상태 |
|---|---|---|
| `Company` | 내부 ID, `LCNS_NO`, `name`, `business_type`, `license_no` | 실제 적재 |
| `Product` | 내부 ID, `PRDLST_REPORT_NO`, 제품명·제품 유형 | 실제 적재 |
| `ProductIngredient` | 제품 원료 행을 표현하는 교차 노드 | 실제 그래프 확장 |
| `Ingredient` | 내부 ID, `surface_name`, 정규화 정보·원료 속성 | 실제 적재; 원료명 단독키 금지 |
| `FunctionalClaim` | 기능성 문구, 선택적 `recognition_no`, 출처·유효기간 | 실제 적재 |
| `AllowedPhrase` | 허용 문구·조건·유효기간 | 스키마; 기본 그래프 미적재 |
| `Advertisement` | `advertisement_id`, 원문·매체·제품 참조 | 조건부/참조 모델 |
| `AdvertisementClaim` | 표현 텍스트·정규화 텍스트·offset | 실제 적재 |
| `ViolationType` | 복합키 `(code, rule_version)`, 명칭·상태 | 실제 적재 |
| `LegalDocument` | 법령명·문서 버전·시행일·출처 | 실제 적재 |
| `LegalProvision` | `provision_id = document_id:chunk_id`, 조·항·호·목·원문·`citation_key` | 실제 적재 |
| `Evidence` | 인용문·locator·source chunk·confidence | 실제 적재 |
| `Case` | 검증된 사건 복합키와 원본 속성 | 실제 적재 |
| `EnforcementAction` | 처분 원본키·기관·일자·사건번호 | 실제 적재 |
| `ReviewRun`, `ReviewDecision`, `LegalReview`, `FollowUpTask` | 백엔드 ID와 상태·결과 | 백엔드 참조 |

`FunctionalClaim.recognition_no`는 유일키가 아니다. 인정번호가 같아도 출처·원료·기능성 문구가 다를 수 있으므로 canonical ID와 출처 범위를 사용한다. `LegalProvision` ID는 `legal_parser.py`의 문서 버전별 `document_id:chunk_id` 규칙을 따른다. `ViolationType`은 `code + rule_version`으로 `seed_legal.cypher`와 동일하게 MERGE한다.

## 5. 관계 정의 및 방향

| 관계 | 허용 방향 | 의미 |
|---|---|---|
| `MANUFACTURES` | `Company → Product` | 구조화된 업체·제품 근거 |
| `CONTAINS` | `Product → Ingredient` | 제품 원료 필드; 필요 시 `ProductIngredient → REFERS_TO → Ingredient` |
| `HAS_CLAIM` | `Ingredient → FunctionalClaim` 또는 `Advertisement → AdvertisementClaim` | 이 두 조합만 허용 |
| `ALLOWS` | `FunctionalClaim → AllowedPhrase` | 인정 기능성과 허용 표현 대조 |
| `ADVERTISED_AS` | `Product → Advertisement` | 제품을 대상으로 하는 광고 |
| `INDICATES_RISK_OF` | `AdvertisementClaim → ViolationType` | 표현의 위반 위험; 확정 판정과 구분 |
| `DETERMINES` | `ReviewDecision → ViolationType` | 승인된 심의 판단 |
| `DEFINED_BY` | `ViolationType → LegalProvision` | 코드가 실제 법령 조항에 의해 정의됨 |
| `SUPPORTED_BY` | `ReviewDecision → Evidence` | 판정 근거 |
| `EVIDENCE_FROM` | `Evidence → LegalProvision` 또는 `LegalDocument` | 조항을 알면 조항, 모르면 문서 |
| `PART_OF` | `LegalProvision → LegalDocument` | 조항과 법령 버전 |
| `ISSUED_FOR` | `EnforcementAction → Company` 또는 `Advertisement` | 처분 대상 |
| `REVIEWED_AS` | `Advertisement → ReviewDecision` | 광고 심의 결과 |
| `ANALYZES` | `ReviewDecision → AdvertisementClaim` | 판단이 분석한 표현 |
| `PRODUCES` | `ReviewRun → ReviewDecision` | 실행이 만든 판단 |
| `HAS_LEGAL_REVIEW` | `ReviewDecision → LegalReview` | 법무 검토 |
| `REQUIRES_FOLLOW_UP` | `LegalReview → FollowUpTask` | 검토 후속 업무 |
| `GENERATES_TASK` | `ReviewDecision → FollowUpTask` | 판단이 생성한 업무 |
| `CONTAINS_EXPRESSION` | `Case` 또는 `EnforcementAction → AdvertisementClaim` | 사례·처분 원문 표현 |
| `CLASSIFIED_AS` | `Case` 또는 `EnforcementAction → ViolationType` | 원자료의 분류 |
| `GROUNDED_IN` | `Case` 또는 `EnforcementAction → LegalProvision` | 원문에서 확인된 조항 |

출처 추적용 확장 관계는 `Document → HAS_CHUNK → Chunk`, `Evidence → CITES → Chunk`, `Evidence → ASSERTS/OBJECT`이다.

### 5.1 v1.2에서 제거한 오류

`PROHIBITS`는 허용 관계가 아니다. 과거 `LegalProvision -[:PROHIBITS]-> ViolationType`는 `ViolationType -[:DEFINED_BY]-> LegalProvision`으로 통일한다. `migrate_schema_v1_1.cypher`가 기존 `PROHIBITS`를 삭제하고 레거시 `LP-LAW-*` 조항을 정리한다. 또한 `INDICATES_RISK_OF`의 주어는 `ReviewDecision`이 아니라 `AdvertisementClaim`이며, 심의 결정의 확정 유형은 `DETERMINES`로 표현한다.

## 6. 법령·위반 유형과 근거

법령 파서는 법령 청크에서 `LegalProvision`과 `LegalDocument`을 만들고 `PART_OF`를 생성한다. 인용 파서가 실제 원문 조항을 찾은 경우에만 `DEFINED_BY`·`GROUNDED_IN`을 생성한다.

```cypher
MERGE (law:LegalDocument {source_id: $source_id})
MERGE (p:LegalProvision {provision_id: row.provision.provision_id})
MERGE (v:ViolationType {code: row.violation.code, rule_version: row.violation.rule_version})
MERGE (e:Evidence {evidence_id: row.evidence.evidence_id})
MERGE (p)-[:PART_OF]->(law)
MERGE (e)-[:EVIDENCE_FROM]->(p)
MERGE (v)-[:DEFINED_BY]->(p)
```

조항을 특정하지 못한 증거는 `Evidence → LegalDocument`에 연결할 수 있지만, 조항이 확인되면 `Evidence → LegalProvision`을 사용한다.

## 7. Neo4j 물리 모델 매핑 예시

Neo4j에서는 온톨로지 클래스를 라벨로, 관계를 방향이 있는 타입으로 매핑한다. 아래는 현재 저장소의 법령 시드와 코드 제약을 반영한 최소 매핑이다.

### 7.1 법령·위반 유형 시드 적재

`data/ontology_validation/ontology_cypher/seed_legal.cypher`의 실제 구조는 다음과 같다.

```cypher
MERGE (law:LegalDocument {source_id: $source_id})
SET law += $law
WITH law
UNWIND $rows AS row
MERGE (p:LegalProvision {provision_id: row.provision.provision_id})
SET p += row.provision
MERGE (v:ViolationType {
  code: row.violation.code,
  rule_version: row.violation.rule_version
})
SET v += row.violation
MERGE (e:Evidence {evidence_id: row.evidence.evidence_id})
SET e += row.evidence
MERGE (p)-[:PART_OF]->(law)
MERGE (e)-[:EVIDENCE_FROM]->(p)
MERGE (v)-[r:DEFINED_BY]->(p)
SET r.evidence_id = row.evidence.evidence_id,
    r.effective_from = row.provision.effective_from,
    r.assertion_type = '법령 규칙'
RETURN count(*) AS law_rows_loaded;
```

### 7.2 주요 라벨·키·관계 매핑

| 온톨로지 클래스 | Neo4j 라벨·식별키 | 주요 관계 |
|---|---|---|
| `Company` | `Company {company_id}`, `LCNS_NO` 보존 | `Company -[:MANUFACTURES]-> Product` |
| `Product` | `Product {product_id}`, `report_no` 보존 | `Product -[:CONTAINS]-> ProductIngredient` |
| `ProductIngredient` | `(product_id, ingredient_occurrence_id)` | `ProductIngredient -[:REFERS_TO]-> Ingredient` |
| `Ingredient` | `Ingredient {ingredient_id}`; 원료명 단독 유일키 금지 | `Ingredient -[:HAS_CLAIM]-> FunctionalClaim` |
| `FunctionalClaim` | `FunctionalClaim {claim_id}`; `recognition_no` 비유일 | `FunctionalClaim -[:ALLOWS]-> AllowedPhrase` |
| `Advertisement` | `Advertisement {advertisement_id}` | `Advertisement -[:HAS_CLAIM]-> AdvertisementClaim` |
| `AdvertisementClaim` | `AdvertisementClaim {claim_id}` | `AdvertisementClaim -[:INDICATES_RISK_OF]-> ViolationType` |
| `ViolationType` | `{code, rule_version}` 복합 식별 | `ViolationType -[:DEFINED_BY]-> LegalProvision` |
| `LegalProvision` | `LegalProvision {provision_id}` = `document_id:chunk_id` | `LegalProvision -[:PART_OF]-> LegalDocument` |
| `LegalDocument` | `LegalDocument {source_id}` | 법령 문서 버전·시행일 보존 |
| `Evidence` | `Evidence {evidence_id}` | `Evidence -[:EVIDENCE_FROM]-> LegalProvision/LegalDocument`, `Evidence -[:CITES]-> Chunk` |
| `ReviewDecision` | `(review_id, version)` 참조 모델 | `ReviewDecision -[:DETERMINES]-> ViolationType`, `SUPPORTED_BY -> Evidence` |

주의: `ViolationType`은 `code + rule_version`, `LegalProvision`은 `document_id:chunk_id`를 사용한다. `PROHIBITS`는 사용하지 않으며, `Evidence → LegalDocument`는 조항을 특정할 수 없을 때만 허용한다. 원료명·인정번호는 단독 유일키로 사용하지 않는다.

## 8. Competency Questions

| ID | 질문 | 주요 경로 |
|---|---|---|
| CQ-01 | 광고 표현에 적용되는 위반 유형은? | `AdvertisementClaim → INDICATES_RISK_OF → ViolationType` |
| CQ-02 | 일반식품의 질병 예방·치료 표현 여부는? | 광고 표현·제품 유형·위반 유형 |
| CQ-03 | 광고 표현이 인정 기능성 범위인가? | `Ingredient → HAS_CLAIM → FunctionalClaim` |
| CQ-04 | 인정 문구가 임의 변형되었나? | `FunctionalClaim → ALLOWS → AllowedPhrase` |
| CQ-05 | 제품 원재료와 주된 기능성은? | `Product → CONTAINS → Ingredient → HAS_CLAIM` |
| CQ-06 | 어린이 기호식품 제한 조건은? | 제품 유형·허용 문구·법령 |
| CQ-07 | 위반 유형의 조항과 원문 출처는? | `DEFINED_BY → PART_OF`, `EVIDENCE_FROM → CITES` |
| CQ-08 | AI 부적합 판정 이유와 코드는? | `DETERMINES`, `SUPPORTED_BY` |
| CQ-09 | 대안 문구와 후속 업무는? | 법무 검토·후속 업무 |
| CQ-10 | 법무 검토 후 게시 가능한가? | 심의 결정·법무 검토 |

실행 쿼리는 `data/ontology_validation/ontology_cypher/cq_01.cypher`~`cq_10.cypher` 및 `cq_questions.csv`에 있다. 실제 데이터 우선 검증 경로는 `real_data/rcq_01_claim_violation.cypher`, `rcq_03_claim_vs_functional.cypher`, `rcq_05_product_ingredients.cypher`, `rcq_07_violation_provision_source.cypher`, `rcq_11_enforcement_multihop.cypher`, `rcq_12_provenance_trace.cypher`이다.

## 9. Multi-hop 추론 시나리오

Multi-hop 추론은 단일 관계의 존재를 확인하는 것이 아니라, 여러 관계를 순차적으로 따라가 하나의 업무 질문에 답하는 방식이다. 각 홉의 노드·관계와 출처를 함께 반환하며, `CANDIDATE`·`UNVERIFIED` 관계는 법적 확정 근거로 사용하지 않는다.

| 질문 | 실제 경로 | 검증 쿼리 |
|---|---|---|
| 광고 표현의 위반 유형·법령 근거·출처는? | `AdvertisementClaim → INDICATES_RISK_OF → ViolationType → DEFINED_BY → LegalProvision → PART_OF → LegalDocument` + `Evidence → CITES → Chunk` | `rcq_01`, `rcq_07`, `rcq_12` |
| 제품의 원재료와 인정 기능성은? | `Product → CONTAINS → ProductIngredient → REFERS_TO → Ingredient → HAS_CLAIM → FunctionalClaim` | `rcq_03`, `rcq_05` |
| 행정처분의 업체·법령·원문은? | `Company ← ISSUED_FOR ← EnforcementAction → GROUNDED_IN → LegalProvision → PART_OF → LegalDocument` | `rcq_11` |

대표 조회:

```cypher
MATCH (c:AdvertisementClaim)-[:INDICATES_RISK_OF]->(v:ViolationType)
      -[:DEFINED_BY]->(p:LegalProvision)-[:PART_OF]->(ld:LegalDocument)
OPTIONAL MATCH (p)<-[:EVIDENCE_FROM]-(ev:Evidence)-[:CITES]->(ch:Chunk)
RETURN c.text, v.code, p.provision_id, ld.title, ev.evidence_id, ch.chunk_id, ev.quote;
```

법령 조항이 실제 색인·원문에서 확인된 경우만 확정하며, `CANDIDATE`·`UNVERIFIED` 관계는 법적 근거로 사용하지 않는다. `INDICATES_RISK_OF`는 위험 후보이고, 심의 확정은 `ReviewDecision → DETERMINES → ViolationType`로 구분한다.

## 10. S-P-O 트리플과 출처 문장 매핑

### 10.1 S-P-O 트리플 정의 표

S-P-O 트리플은 그래프의 한 관계를 주어(Subject)·관계(Predicate)·목적어(Object)와 근거 정보로 표현한 레코드다. 법령 규칙, 실제 데이터, 가상 예시를 `assertion_type`으로 구분한다.

| 필드 | 기록 내용 |
|---|---|
| `triple_id` | 트리플 ID |
| `subject_class` / `subject_id` | 주어 노드의 클래스와 식별자 |
| `predicate` | 관계 타입 |
| `object_class` / `object_id` | 목적어 노드의 클래스와 식별자 |
| `assertion_type` | 법령 규칙 / 실제 데이터 / 가상 예시 |
| `source_id` | 원천 데이터 ID |
| `evidence_id` | 근거 표의 ID |
| `locator` | 문서·청크·페이지·조항 등 근거 위치 |
| `quote` | 주장을 뒷받침하는 출처 원문 문장 |
| `valid_time` | 해당 사실·규칙의 적용 기간 |
| `extraction_method` | 구조화 필드·규칙 매핑·원문 추출 등 생성 방법 |
| `model_version` | 추출·판단 모델 버전(해당 시) |
| `confidence` / `review_status` | 신뢰도와 검토 상태 |

필수 식별 필드는 `triple_id`, `subject_class`, `subject_id`, `predicate`, `object_class`, `object_id`, `assertion_type`, `source_id`, `evidence_id`다. `predicate`와 주어·목적어 조합은 `common.py`의 `RELATION_ENDPOINTS`를 통과해야 한다.

| ID | Subject — Predicate — Object | 근거·상태 |
|---|---|---|
| `T-LAW-02` | `ViolationType — DEFINED_BY — LegalProvision` | v1.2 법령 매핑; 최신 원문·조항 ID 확인 필요 |
| `T-TEST-01` | `AdvertisementClaim — INDICATES_RISK_OF — ViolationType` | 가상 테스트 입력의 위험 후보; 확정 판정 아님 |
| `T-DOC-01` | `LegalProvision — PART_OF — LegalDocument` | v1.2 문서 버전과 조항의 구조 관계 |
| `T-EV-01` | `Evidence — EVIDENCE_FROM — LegalProvision` | 인용문이 특정 조항에서 확인된 근거 |
| 설계 예시 | `Evidence — EVIDENCE_FROM — LegalDocument` | 조항을 식별할 수 없을 때의 보류 가능한 출처 연결 |

`LegalProvision — PROHIBITS — ViolationType`는 v1.2에서 사용하지 않는다. 같은 법령 근거는 `ViolationType — DEFINED_BY — LegalProvision`으로 표현한다.

### 10.2 출처 매핑 표

| Evidence ID | Source ID | 출처명·버전 | 근거 위치 | 연결 Triple | 확인 상태 |
|---|---|---|---|---|---|
| `E-LAW-01` | `SRC-01` | 식품 등의 표시·광고에 관한 법률, [시행 2025.9.19] | 제8조제1항 및 `citation_key` | `T-LAW-02` | 원문 대조 |
| `E-LAW-02` | `SRC-01` | 식품 등의 표시·광고에 관한 법률 시행령, 대통령령 제35734호, [시행 2025.9.19] | 제3조 및 별표 1 제1호 | `T-LAW-02` | 원문 대조 |
| `E-TEST-01` | `SRC-07` | 팀 테스트 데이터·가상 예시 | 테스트 데이터의 광고 표현 | `T-TEST-01` | 가상 데이터 |
| `E-PROV-01` | `SRC-01` | 실제 법령 원문 청크 | `document_id:chunk_id` | `T-DOC-01` / `T-EV-01` | `source_confirmed` |

원문 대조 결과, 법률은 제8조의 부당한 표시·광고 금지 조항을, 시행령은 제3조에서 구체적 내용을 별표 1로 정하도록 규정한다. 저장소의 법령 청크·인덱스 기준으로 문서 버전과 조항 위치를 확인했으며, 실제 적재 시 `citation_key`, `provision_id`, `source_chunk_id`를 함께 보존한다.

출처 매핑은 `Evidence → CITES → Chunk`, `Evidence → EVIDENCE_FROM → LegalProvision` 또는 `LegalDocument`로 추적한다. 조항이 확인되지 않은 경우에는 법령 문서까지만 연결하며, 원문이 없는 인용으로 `LegalProvision`을 새로 생성하지 않는다.

## 11. 실제 그래프 현황

`docs/images/graph_structure_kgeval.json`(`kgeval`, 2026-12-02) 기준 주요 노드 수:

### 11.1 노드 수

| 노드 | 수 | 노드 | 수 |
|---|---:|---|---:|
| ProductIngredient | 6,597 | Company | 5,673 |
| EnforcementAction | 5,060 | Ingredient | 1,391 |
| LegalProvision | 1,293 | Product | 904 |
| FunctionalClaim | 555 | AdvertisementClaim | 507 |
| Document | 161 | Case | 98 |
| LegalDocument | 36 | ViolationType | 29 |

전체 주요 노드에는 `Evidence` 21,745개와 `Chunk` 10,369개도 포함된다.

대표 관계는 `ViolationType → DEFINED_BY → LegalProvision` 52건, `LegalProvision → PART_OF → LegalDocument` 1,233건, `Evidence → EVIDENCE_FROM → LegalProvision` 48건, `EnforcementAction → GROUNDED_IN → LegalProvision` 5,224건이다. 전체 수량·방향은 JSON 및 `.mmd`를 기준으로 하며, `AllowedPhrase`와 일부 심의 관계처럼 스키마에는 있으나 현재 그래프에 없는 항목은 실제 적재로 간주하지 않는다.

## 12. 품질 검증·논리 일관성·변경 관리

| 검증 ID | 검증 내용 | 인수 조건 | 결과/증빙 |
|---|---|---|---|
| **VAL-01** | 제품·업체 필수 식별자 | `PRDLST_REPORT_NO`, `LCNS_NO` 누락·비정상 중복 없음 | 원본 필드·스키마 기준 확인; 별도 자동검증 필요 |
| **VAL-02** | 중복·복합키 검증 | `ViolationType`은 `code + rule_version`; 인정번호·처분번호 단독 PK 금지 | **부분 실패**: seed 테스트 3건 실패, 별표 1 `(1, 아)` 원문 매핑 누락 |
| **VAL-03** | 식품유형 의미 분리 | `product_category`와 `PRDLST_DCNM` 혼용 0건 | 매퍼·스키마 필드 분리 확인 |
| **VAL-04** | 관계 방향·카디널리티 | `common.py`의 `RELATION_ENDPOINTS` 위반 0건 | **PASS: 38건** (`test_relation_endpoints.py`) |
| **VAL-05** | 법적 근거 추적 | `DEFINED_BY`, `GROUNDED_IN`, `PART_OF`가 실제 조항·문서와 연결 | 법령 ID·후보 guard 테스트 통과; seed 매핑 실패 건 보완 필요 |
| **VAL-06** | CQ 답변 가능성 | CQ-01~CQ-10에 그래프 경로와 검증 쿼리 존재 | 쿼리 파일 존재; Neo4j 환경변수 미설정으로 실행 미완료 |
| **VAL-07** | 심의 결과 구분 | AI 심의·법무 검토·후속 업무를 별도 참조 모델로 관리 | `../ERD/ERD_v0.6.dbml`, `reviews/schemas.py` 대조 |
| **VAL-08** | 법령 버전 관리 | 법령·고시에 `source_id`, 시행일·유효기간·버전 정보 존재 | 법령 파서·인덱스 테스트 통과; seed 매핑 실패 건 별도 |
| **VAL-09** | 재심의 이력 보존 | `ReviewRun`과 `(review_id, version)` 판단 이력 추적 가능 | ERD의 `reports.version`, `review_runs` 구조 확인 |
| **VAL-10** | 판단 근거 연결 | 근거가 필요한 관계에 `Evidence`, `source_chunk_id`, locator, quote 연결 | Evidence 계약·법적 후보 guard 테스트 통과 |

변경 시 최신 스키마 → `common.py` → 파서·매퍼 → seed/migration → CQ·그래프 수량 순으로 재검증하고, 버전·기준일·관계 방향·마이그레이션 여부·검증 결과를 기록한다.

## 13. 작성·제출 체크리스트

기존 양식 문서의 체크 상태를 옮겼다. 항목의 완료 표시는 위 검증표의 실패·미완료 항목을 대체하지 않는다.

- [ ] 도메인 범위·이해관계자·제외 범위 정의
- [x] CQ 10개 이상 및 각 질문의 그래프 경로
- [x] 데이터 출처·라이선스·접근권한·EDA
- [x] 엔터티 클래스·식별자·속성·예시
- [x] 관계 타입·방향·카디널리티·유효기간
- [x] 동의어·상하위·예외·개인정보 처리
- [x] S-P-O 5개 이상과 출처 문장 매핑
- [x] Multi-hop 추론 사례 및 근거 추적
- [x] 금지 관계·논리 일관성·필수 속성 검증
- [x] Neo4j 매핑·제약조건 및 다음 산출물 연계
- [x] 온톨로지 버전·검토자·변경 이력·승인 항목 기재 (승인 여부는 별도 확인)

## 14. 검토·수정 이력

| 일자 | 버전 | 검토자 | 지적사항 | 조치·증빙 | 승인 기록 |
|---|---|---|---|---|---|
| 2026-11-24 | v0.1 | 김수민 | 핵심 용어 문서를 설계서 형식으로 재구성 | CQ, 클래스, 관계, 트리플, 추론 경로 작성 | 없음 |
| 2026-11-26 | v1.0 | 김수민 | 온톨로지 시각화, 개체·관계 정의의 일관성, 실제 법령 기반 트리플 매핑 및 CQ 검증 결과 | 온톨로지 다이어그램 제출, 실제 법령 기반으로 수정 | 없음 |
| 2026-11-27 | v1.1 | 김수민 | 개체·관계 불일치, 검증자료 필요 | 기록 없음 | 기록 없음 |
| 2026-12-05 | v1.2 | 김유건 | 최신 온톨로지 관계 정의 반영 | 관계 정의, Neo4j 예시, Multi-hop 추론 시나리오, S-P-O 트리플 | 없음 |


## 원본 전문 보존

아래는 통합 전 문서의 전문이다. 당시 기록과 현재 기준이 다를 수 있으므로 위 본문을 현재 안내로 사용한다. 원본 문구를 코드 블록으로 실었으며 줄 끝 공백만 정리했다.

<details>
<summary>[도메인온톨로지] MLE_도메인_온톨로지_설계서(양식 맞춤)_v1.2.md · Git 원본 SHA-256 4d4b149ab42d42d630467aa5bc7ddc3f44a5d99b642c1e9aa15b8ab98d9db8c6</summary>

~~~~~markdown
도메인 온톨로지 설계서

| 관리 항목  | 팀 작성 내용  |
| :---- | :---- |
| **프로젝트/팀**  | 식품 광고 심의 후속조치 및 게시 검증 AI 에이전트 / 3팀  |
| **작성자·검토자**  | 김수민 / 윤차주 강사님, 민경규 멘토님  |
| **작성일·버전**  | 2026-12-02 (기준일) / v1.2  |
| **연계 일정**  | 최신 일정 확인 필요  |
| **저장소·증빙**  | \[GitHub URL / diagrams / ontology / tests\]  |
| **문서 상태**  | □ 초안 □ 검토 ☑ 보완 □ 승인  |

| 항목  | 내용  |
| :---- | :---- |
| 기준일  | 2026-12-02 측정 그래프 및 저장소 구현 기준  |
| 사실상 기준  | docs/Neo4j\_그래프\_스키마\_설계서v1.2.md  |
| 구현 기준  | src/data\_extraction/common.py, legal\_parser.py, structured\_mapper.py  |
| 검증 기준  | data/ontology\_validation/ontology\_cypher/의 seed·migration·CQ  |

**1\. 설계 목적 및 도메인 경계**
목적: 식품 광고 문구를 식품 관련 법령·고시·인정 기능성 및 허용 문구와 대조할 수 있도록 제품, 원재료, 기능성 인정, 광고 표현, 위반 유형, 법적 근거 및 심의 판단을 지식그래프로 구조화한다. 이를 통해 AI 에이전트가 광고 문구의 위반 위험을 사전에 검토하고 판단 근거와 법적 근거를 함께 제시하며, 부적합 문구에 대해서는 허용 범위 내의 대안 문구를 생성할 수 있도록 지원한다.

AI의 적합·부적합 판단은 내부 업무용 라벨이며 자율심의기구의 법정 심의 결과나 행정기관의 처분을 대체하지 않는다.

Review, ReviewRun, Report, LegalSubmission 등은 백엔드 업무 원장이고, Neo4j에서는 필요한 참조 모델만 사용한다.

1. document\_id, chunk\_id, parent\_id, PRDLST\_REPORT\_NO, LCNS\_NO 등 원본 키로 확인되는 관계만 확정한다.
2. 문자열 공출현·유사성만으로 원료, 제품, 법령 조항을 병합하지 않는다.
3. 법령 조항은 문서 버전별로 관리한다. 원문에서 확인되지 않은 조항은 가짜 LegalProvision으로 만들지 않는다.
4. 관계 방향은 주어에서 대상으로 통일하며, 허용 조합은 common.py의 RELATION\_ENDPOINTS를 따른다



| 구분  | 실무 샘플  | 팀 작성  |
| :---- | :---- | :---- |
| **도메인**  | 식품광고 법무 심의  | 식품 광고 심의 및 게시 전 위반 위험 검토  |
| **대상 사용자**  | 임직원, HR 담당자, 규정 관리자  | 마케팅 담당자, 법무 담당자, 시스템 관리자  |
| **포함 범위**  | 건강기능식품, 일반식품, 어린이 기호식품  | 식품 유형 분류, 제품·업체·원재료 정보, 기능성 인정, 허용 문구, 광고 표현, 위반 유형, 법령·고시 근거, AI 심의 법무 검토, 후속 조치  |
| **제외 범위**  | 법무팀 검토 과정  | 법무 담당자가 직접 수행하는 법률적 판단 및 광고 문구의 법률 검토 업무  |
| **핵심 데이터**  | 법령정보, 규정 PDF, 해설서, 사례집.  | 식품 관련 법령·고시, 제품·업체 공공데이터, 기능성 원료·인정 정보, 행정처분 데이터, 광고 문구,  AI 심의 보고서  |
| **운영 제약**  | 추가 필요.  | 법령·고시 현행 버전 관리, 판단 근거 추적, 제품·업체 식별자 관리, 개인정보 및 접근권한 관리, AI 판단과 법정 판단 구분  |



**2\. 핵심 업무 질문(Competency Questions, CQ)**
작성 원칙: 각 CQ는 그래프 경로·필요 엔터티·검증 가능한 기대 답변과 연결합니다. 최소 10개를 팀별로 작성합니다.

| ID  | 질문  | 주요 경로  |
| :---- | :---- | :---- |
| CQ-01  | 광고 표현에 적용되는 위반 유형은?  | AdvertisementClaim → INDICATES\_RISK\_OF → ViolationType  |
| CQ-02  | 일반식품의 질병 예방·치료 표현 여부는?  | 광고 표현·제품 유형·위반 유형  |
| CQ-03  | 광고 표현이 인정 기능성 범위인가?  | Ingredient → HAS\_CLAIM → FunctionalClaim  |
| CQ-04  | 인정 문구가 임의 변형되었나?  | FunctionalClaim → ALLOWS → AllowedPhrase  |
| CQ-05  | 제품 원재료와 주된 기능성은?  | Product → CONTAINS → Ingredient → HAS\_CLAIM  |
| CQ-06  | 어린이 기호식품 제한 조건은?  | 제품 유형·허용 문구·법령  |
| CQ-07  | 위반 유형의 조항과 원문 출처는?  | DEFINED\_BY → PART\_OF, EVIDENCE\_FROM → CITES  |
| CQ-08  | AI 부적합 판정 이유와 코드는?  | DETERMINES, SUPPORTED\_BY  |
| CQ-09  | 대안 문구와 후속 업무는?  | 법무 검토·후속 업무  |
| CQ-10  | 법무 검토 후 게시 가능한가?  | 심의 결정·법무 검토  |

실행 쿼리는 data/ontology\_validation/ontology\_cypher/cq\_01.cypher\~cq\_10.cypher 및 cq\_questions.csv에 있다. 실제 데이터 우선 검증 경로는 real\_data/rcq\_01\_claim\_violation.cypher, rcq\_03\_claim\_vs\_functional.cypher, rcq\_05\_product\_ingredients.cypher, rcq\_07\_violation\_provision\_source.cypher, rcq\_11\_enforcement\_multihop.cypher, rcq\_12\_provenance\_trace.cypher이다.

**3\. 원천 데이터 및 도메인 용어집**

원천 데이터는 법령·공공데이터·행정처분·백엔드 업무 원장으로 구분한다. 각 원천의 원문 위치, 버전·시행일, 식별자와 접근 권한을 보존하여 그래프의 주장과 근거를 역추적할 수 있어야 한다.

| 용어  |  | 정의  |  | 구현 및 주의사항  |  |
| :---- | :---- | :---- | :---- | :---- | :---- |
| **식품등**  |  | 식품, 식품첨가물, 기구, 용기·포장, 건강기능식품을 포괄하는 상위 개념  |  | 개별 식품 유형과 구분  |  |
| **일반식품**  |  | 건강기능식품이 아닌 식품  |  | 서비스 코드 \`GENERAL\_FOOD\`  |  |
| **건강기능식품**  |  | 기능성 원료 또는 성분을 사용해 기능성을 표시할 수 있는 식품  |  | HEALTH\_FUNCTIONAL\_FOOD; 인정 기능성 원문과 대조  |  |
| **어린이 기호식품**  |  | 어린이가 선호하거나 자주 먹는 식품 중 법령으로 지정된 식품  |  | \`CHILDREN\_PREFERRED\_FOOD; 별도 제한 조건 확인   |  |
| **제품**   |  | 판매·신고 단위의 식품 또는 건강기능식품  |  | Product; PRDLST\_REPORT\_NO 보존  |  |
| **업체**  |  | 제품의 제조·판매·수입 등 원본에 표시된 사업자  |  | Company; LCNS\_NO 보존  |  |
| **원료 / 원재료**   |  | 제품에 사용되거나 기능성 인정 대상이 되는 물질·성분   |  | Ingredient; 표기명만으로 표준 원료를 확정하지 않음  |  |
| **허용 문구**  |  | 인정 기능성과 조건에 따라 공식적으로 사용할 수 있는 표현  |  | AllowedPhrase; 현재 기본 그래프에는 미적재  |  |
| **기능성 인정**   |  | 기능성 원료·성분에 대해 공식 자료가 인정한 기능성 내용   |  | FunctionalClaim; 인정번호는 비유일 속성 \`  |  |
| **광고**  |  | 제품을 대상으로 게시·검토하는 원문 입력  |  | Advertisement; 백엔드 review\_id 또는 평가 샘플 ID와 연결  |  |
| **광고 표현**  |  | 광고 원문에서 추출한 문장·구·단어  |  | AdvertisementClaim; 위험 후보와 확정 판정을 구분  |  |
| **위반 유형**  |  | 광고 표현 또는 행위가 해당할 수 있는 표준 위반 분류  |  | ViolationType; code \+ rule\_version  |  |
| **법령 문서**  |  | 법률·시행령·고시 등 특정 버전의 문서  |  | LegalDocument; 시행일과 출처 보존  |  |
| **법령 조항**  |  | 법령 문서의 조·항·호·목 단위 원문 청크  |  | LegalProvision; document\_id:chunk\_id  |  |
| **근거**  |  | 주장·판단·관계가 어디에서 확인되었는지를 나타내는 인용 정보  |  | Evidence; 인용문·locator·source chunk 보존  |  |
| **사례**  |  | 위반 사례 원문과 그 분류·표현·법령 근거  |  | Case; 원문에 명시된 경우만 관계 생성  |  |
| **행정처분**  |  | 행정기관이 처분 원문에 기록한 조치  |  | EnforcementAction; 사례 확장으로 분류 가능  |  |
| **심의 실행**  |  | AI 심의·추천·재심의 한 번의 실행 기록  |  | ReviewRun; 백엔드 원장 참조  |  |
| **심의 판단**  |  | 한 실행·버전에 대한 적합/부적합 판단과 근거  |  | ReviewDecision; DETERMINES, SUPPORTED\_BY  |  |
| **법무 검토**  |  | 적합 보고서 이후 법무 담당자가 남기는 검토 상태·의견  |  | LegalReview; 백엔드 legal\_submissions 참조  |  |
| **후속 업무**  |  | 법무 검토·심의 결과로 생성되는 업무  |  | FollowUpTask; Neo4j에는 참조 모델로 사용  |  |
| **원문 청크**  |  | 출처 문서를 검색·인용 가능한 단위로 나눈 텍스트  |  | Chunk; Document → HAS\_CHUNK → Chunk  |  |
| **검증 상태**  |  | 관계·노드의 근거와 검토 수준  |  | source\_confirmed, system\_candidate, pending 등을 구분  |  |
| **적용 기간** |  | 법령·고시·허용 문구가 유효한 시간 범위  |  | effective\_from, effective\_to  |  |
| **데이터 ID**  | **원천 데이터 출처** |  | **그래프에 반영되는 정보**  |  | **권한/라이선스**  |
| **SRC-01**  | 식품표시광고법 및 시행령 별표 1  |  | LegalDocument, LegalProvision, 위반 유형의 조·항·호·목 근거 |  | 조문 구조, 시행일, 현행 여부; 국가법령정보센터 등 공개 범위 확인     |
| **SRC-02**   | 식품 등의 부당한 표시·광고의 내용 기준 고시  |  | 법령·고시 문서 버전, 허용·제한 표현, 시행일  |  | 발령번호, 시행일, 개정 이력; 공공 법령·고시 이용조건 확인  |
| **SRC-03**  | 건강기능식품법 및 기능성 원료 인정 정보  |  | Ingredient, FunctionalClaim, 선택적 recognition\_no, 기능성 문구·섭취량·주의사항   |  | 인정번호 중복, 인정 원문·적용 원료·유효기간; 공공데이터 이용조건 확인   |
| **SRC-04**  | 제품·업체 공공데이터 및 식품 원료 데이터  |  | Product, Company, Ingredient, MANUFACTURES, CONTAINS  |  | PRDLST\_REPORT\_NO, LCNS\_NO 누락·중복, 코드 정합성; 공공데이터 이용조건 확인  |
| **SRC-05**  | 식품안전나라 등 행정처분 데이터  |  | EnforcementAction, 처분 대상·위반 유형·법령 인용·GROUNDED\_IN  |  | 처분번호·상세번호 중복, 처분기간, 법령 근거 연결; 공개 범위 확인    |
| **SRC-06**  | 백엔드reviews, review\_runs, reports, legal\_submissions  |  | Advertisement, ReviewRun, ReviewDecision, LegalReview, FollowUpTask 참조 모델  |  | 필드 구조, 상태 코드, violationCode, 보고서 버전·권한; 내부 접근권한  |
| **SRC-07**  | 핵심 용어 통합 정리 문서  |  | 노드명·관계명·동의어·정의의 기준  |  | 용어 정의와 키·관계의 일관성; 내부 문서  |

**3-1. 원천별 식별·보존 규칙**
법령과 고시는 document\_id, chunk\_id, citation\_key, effective\_from, effective\_to를 보존한다. 동일 조항이라도 문서 버전이 다르면 별도 LegalProvision으로 관리한다.
제품·업체는 각각 PRDLST\_REPORT\_NO, LCNS\_NO를 원본 속성으로 보존한다. 이름만으로 제품·업체를 병합하지 않는다.
기능성 인정번호는 YYYY-N으로 정규화할 수 있지만 단독 유일키로 사용하지 않는다. 원료·문서·기능성 문구의 출처 범위를 함께 보존한다.
광고 원문은 Advertisement와 AdvertisementClaim으로 분리하고, 표현의 원문 위치·offset·추출 방법을 보존한다.
백엔드 보고서의 findings에는 문장별 violationCode, 근거 sources, 참고 사례, 대안 문구가 포함될 수 있으며, 이는 Neo4j의 판단·근거 참조에 사용한다.

**4\. 온톨로지 개념 모델 및 시각화**

| 클래스  | 식별키·주요 속성  | 상태  |
| :---- | :---- | :---- |
| Company  | 내부 ID, LCNS\_NO, name, business\_type, license\_no  | 실제 적재  |
| Product  | 내부 ID, PRDLST\_REPORT\_NO, 제품명·제품 유형  | 실제 적재  |
| ProductIngredient  | 제품 원료 행을 표현하는 교차 노드  | 실제 그래프 확장  |
| Ingredient  | 내부 ID, surface\_name, 정규화 정보·원료 속성  | 실제 적재; 원료명 단독키 금지  |
| FunctionalClaim  | 기능성 문구, 선택적 recognition\_no, 출처·유효기간  | 실제 적재  |
| AllowedPhrase  | 허용 문구·조건·유효기간  | 스키마; 기본 그래프 미적재  |
| Advertisement  | advertisement\_id, 원문·매체·제품 참조  | 조건부/참조 모델  |
| AdvertisementClaim  | 표현 텍스트·정규화 텍스트·offset  | 실제 적재  |
| ViolationType  | 복합키 (code, rule\_version), 명칭·상태  | 실제 적재  |
| LegalDocument  | 법령명·문서 버전·시행일·출처  | 실제 적재  |
| LegalProvision  | provision\_id \= document\_id:chunk\_id, 조·항·호·목·원문·citation\_key  | 실제 적재  |
| Evidence  | 인용문·locator·source chunk·confidence  | 실제 적재  |
| Case  | 검증된 사건 복합키와 원본 속성  | 실제 적재  |
| EnforcementAction  | 처분 원본키·기관·일자·사건번호  | 실제 적재  |
| ReviewRun, ReviewDecision, LegalReview, FollowUpTask  | 백엔드 ID와 상태·결과  | 백엔드 참조  |

FunctionalClaim.recognition\_no는 유일키가 아니다. 인정번호가 같아도 출처·원료·기능성 문구가 다를 수 있으므로 canonical ID와 출처 범위를 사용한다. LegalProvision ID는 legal\_parser.py의 문서 버전별 document\_id:chunk\_id 규칙을 따른다. ViolationType은 code \+ rule\_version으로 seed\_legal.cypher와 동일하게 MERGE한다.

docs/images/graph\_structure\_kgeval.json(kgeval, 2026-12-02) 기준 주요 노드 수:

| 노드  | 수  | 노드  | 수  |
| :---- | :---- | :---- | :---- |
| Evidence  | 21,745  | Chunk  | 10,369  |
| ProductIngredient  | 6,597  | Company  | 5,673  |
| EnforcementAction  | 5,060  | Ingredient  | 1,391  |
| LegalProvision  | 1,293  | Product  | 904  |
| FunctionalClaim  | 555  | AdvertisementClaim  | 507  |
| Document  | 161  | Case  | 98  |
| LegalDocument  | 36  | ViolationType  | 29  |

전체 주요 노드에는 Evidence 21,745개와 Chunk 10,369개도 포함된다.
대표 관계는 ViolationType → DEFINED\_BY → LegalProvision 52건, LegalProvision → PART\_OF → LegalDocument 1,233건, Evidence → EVIDENCE\_FROM → LegalProvision 48건, EnforcementAction → GROUNDED\_IN → LegalProvision 5,224건이다. 전체 수량·방향은 JSON 및 .mmd를 기준으로 하며, AllowedPhrase와 일부 심의 관계처럼 스키마에는 있으나 현재 그래프에 없는 항목은 실제 적재로 간주하지 않는다.

**5\. 관계 정의 및 카디널리티**

| 관계  | 허용 방향  | 의미  |
| :---- | :---- | :---- |
| MANUFACTURES  | Company → Product  | 구조화된 업체·제품 근거  |
| CONTAINS  | Product → Ingredient  | 제품 원료 필드; 필요 시 ProductIngredient → REFERS\_TO → Ingredient  |
| HAS\_CLAIM  | Ingredient → FunctionalClaim 또는 Advertisement → AdvertisementClaim  | 이 두 조합만 허용  |
| ALLOWS  | FunctionalClaim → AllowedPhrase  | 인정 기능성과 허용 표현 대조  |
| ADVERTISED\_AS  | Product → Advertisement  | 제품을 대상으로 하는 광고  |
| INDICATES\_RISK\_OF  | AdvertisementClaim → ViolationType  | 표현의 위반 위험; 확정 판정과 구분  |
| DETERMINES  | ReviewDecision → ViolationType  | 승인된 심의 판단  |
| DEFINED\_BY  | ViolationType → LegalProvision  | 코드가 실제 법령 조항에 의해 정의됨  |
| SUPPORTED\_BY  | ReviewDecision → Evidence  | 판정 근거  |
| EVIDENCE\_FROM  | Evidence → LegalProvision 또는 LegalDocument  | 조항을 알면 조항, 모르면 문서  |
| PART\_OF  | LegalProvision → LegalDocument  | 조항과 법령 버전  |
| ISSUED\_FOR  | EnforcementAction → Company 또는 Advertisement  | 처분 대상  |
| REVIEWED\_AS  | Advertisement → ReviewDecision  | 광고 심의 결과  |
| ANALYZES  | ReviewDecision → AdvertisementClaim  | 판단이 분석한 표현  |
| PRODUCES  | ReviewRun → ReviewDecision  | 실행이 만든 판단  |
| HAS\_LEGAL\_REVIEW  | ReviewDecision → LegalReview  | 법무 검토  |
| REQUIRES\_FOLLOW\_UP  | LegalReview → FollowUpTask  | 검토 후속 업무  |
| GENERATES\_TASK  | ReviewDecision → FollowUpTask  | 판단이 생성한 업무  |
| CONTAINS\_EXPRESSION  | Case 또는 EnforcementAction → AdvertisementClaim  | 사례·처분 원문 표현  |
| CLASSIFIED\_AS  | Case 또는 EnforcementAction → ViolationType  | 원자료의 분류  |
| GROUNDED\_IN  | Case 또는 EnforcementAction → LegalProvision  | 원문에서 확인된 조항  |

출처 추적용 확장 관계는 Document → HAS\_CHUNK → Chunk, Evidence → CITES → Chunk, Evidence → ASSERTS/OBJECT이다.

**5-1. v1.2에서 제거한 오류**
PROHIBITS는 허용 관계가 아니다. 과거 LegalProvision \-\[:PROHIBITS\]-\> ViolationType는 ViolationType \-\[:DEFINED\_BY\]-\> LegalProvision으로 통일한다. migrate\_schema\_v1\_1.cypher가 기존 PROHIBITS를 삭제하고 레거시 LP-LAW-\* 조항을 정리한다. 또한 INDICATES\_RISK\_OF의 주어는 ReviewDecision이 아니라 AdvertisementClaim이며, 심의 결정의 확정 유형은 DETERMINES로 표현한다.

**6\. 법령·위반 유형과 근거**
법령 파서는 법령 청크에서 LegalProvision과 LegalDocument을 만들고 PART\_OF를 생성한다. 인용 파서가 실제 원문 조항을 찾은 경우에만 DEFINED\_BY·GROUNDED\_IN을 생성한다.

```
MERGE (law:LegalDocument {source_id: $source_id})
MERGE (p:LegalProvision {provision_id: row.provision.provision_id})
MERGE (v:ViolationType {code: row.violation.code, rule_version: row.violation.rule_version})
MERGE (e:Evidence {evidence_id: row.evidence.evidence_id})
MERGE (p)-[:PART_OF]->(law)
MERGE (e)-[:EVIDENCE_FROM]->(p)
MERGE (v)-[:DEFINED_BY]->(p)
```

조항을 특정하지 못한 증거는 Evidence → LegalDocument에 연결할 수 있지만, 조항이 확인되면 Evidence → LegalProvision을 사용한다.

**7\. S-P-O 트리플과 출처 문장 매핑**

**7-1. S-P-O 트리플 정의 표**
S-P-O 트리플은 그래프의 한 관계를 주어(Subject)·관계(Predicate)·목적어(Object)와 근거 정보로 표현한 레코드다. 법령 규칙, 실제 데이터, 가상 예시를 assertion\_type으로 구분한다.

| 필드  | 기록 내용  |
| :---- | :---- |
| **triple\_id**  | 트리플 ID  |
| **subject\_class / subject\_id**  | 주어 노드의 클래스와 식별자  |
| **predicate**  | 관계 타입  |
| **object\_class / object\_id**  | 목적어 노드의 클래스와 식별자  |
| **assertion\_type**  | 법령 규칙 / 실제 데이터 / 가상 예시  |
| **source\_id**  | 원천 데이터 ID   |
| **evidence\_id**  | 근거 표의 ID  |
| **locator**  | 문서·청크·페이지·조항 등 근거 위치  |
| **quote**  | 주장을 뒷받침하는 출처 원문 문장  |
| **valid\_time**  | 해당 사실·규칙의 적용 기간  |
| **extraction\_method**  | 구조화 필드·규칙 매핑·원문 추출 등 생성 방법  |
| **model\_version**  | 추출·판단 모델 버전(해당 시)  |
| **confidence / review\_status**  | 신뢰도와 검토 상태  |


필수 식별 필드는 triple\_id, subject\_class, subject\_id, predicate, object\_class, object\_id, assertion\_type, source\_id, evidence\_id다. predicate와 주어·목적어 조합은 common.py의 RELATION\_ENDPOINTS를 통과해야 한다.

| ID  | Subject — Predicate — Object  | 근거 / 상태  |
| :---- | :---- | :---- |
| T-LAW-02  | ViolationType — DEFINED\_BY — LegalProvision  | v1.2 법령 매핑; 최신 **원문·조항 ID** 확인 필요  |
| T-TEST-01  | AdvertisementClaim — INDICATES\_RISK\_OF — ViolationType  | 가상 테스트 입력의 위험 후보; 확정 판정 아님  |
| T-DOC-01  | LegalProvision — PART\_OF — LegalDocument  | v1.2 문서 버전과 조항의 구조 관계  |
| T-EV-01  | Evidence — EVIDENCE\_FROM — LegalProvision  | 인용문이 특정 조항에서 확인된 근거  |
| 설계 예시  | Evidence — EVIDENCE\_FROM — LegalDocument | 조항을 식별할 수 없을 때의 보류 가능한 출처 연결  |

LegalProvision — PROHIBITS — ViolationType는 v1.2에서 사용하지 않는다. 같은 법령 근거는 ViolationType — DEFINED\_BY — LegalProvision으로 표현한다.

**6-2. 출처 매핑 표**

| Evidence ID  | Source ID  | 출처명·버전  | 근거 위치  | 연결 Triple  | 확인 상태  |
| :---- | :---- | :---- | :---- | :---- | :---- |
| **E-LAW-01**  | SRC-01  | 식품 등의 표시·광고에 관한 법률, \[시행 2025.9.19\]    | 제8조제1항 citation\_key   | T-LAW-02  | 원문 대조  |
| **E-LAW-02**  | SRC-01  | 식품 등의 표시·광고에 관한 법률 시행령, 대통령령 제35734호, \[시행 2025.9.19\]    | 제3조 및 별표 1 제1호  | T-LAW-02  | 원문 대조  |
| **E-TEST-01**  | SRC-07   | 팀 테스트 데이터, 가상 예시  | 테스트 데이터의 광고 표현 | T-TEST-01  | 가상 데이터  |
| **E-PROV-01**  | SRC-01  | 실제 법령 원문 청크  | document\_id:chunk\_id  | T-DOC-01 / T-EV-01  | source\_confirmed  |

원문 대조 결과, 법률은 제8조의 부당한 표시·광고 금지 조항을, 시행령은 제3조에서 구체적 내용을 별표 1로 정하도록 규정한다. 저장소의 법령 청크·인덱스 기준으로 문서 버전과 조항 위치를 확인했으며, 실제 적재 시 citation\_key, provision\_id, source\_chunk\_id를 함께 보존한다.
출처 매핑은 Evidence → CITES → Chunk, Evidence → EVIDENCE\_FROM → LegalProvision 또는 LegalDocument로 추적한다. 조항이 확인되지 않은 경우에는 법령 문서까지만 연결하며, 원문이 없는 인용으로 LegalProvision을 새로 생성하지 않는다.

**8\. Multi-hop 추론 시나리오**
Multi-hop 추론은 단일 관계의 존재를 확인하는 것이 아니라, 여러 관계를 순차적으로 따라가 하나의 업무 질문에 답하는 방식이다. 각 홉의 노드·관계와 출처를 함께 반환하며, \`CANDIDATE\`·\`UNVERIFIED\` 관계는 법적 확정 근거로 사용하지 않는다.


| 질문  | 실제 경로  | 검증 쿼리  |
| :---- | :---- | :---- |
| **광고 표현의 위반 유형·법령 근거·출처는?**  | AdvertisementClaim → INDICATES\_RISK\_OF → ViolationType → DEFINED\_BY → LegalProvision → PART\_OF → LegalDocument \+ Evidence → CITES → Chunk  | rcq\_01, rcq\_07, rcq\_12  |
| **제품의 원재료와 인정 기능성은?**    | Product → CONTAINS → ProductIngredient → REFERS\_TO → Ingredient → HAS\_CLAIM → FunctionalClaim  | rcq\_03, rcq\_05  |
| **행정처분의 업체·법령·원문은?**  | Company ← ISSUED\_FOR ← EnforcementAction → GROUNDED\_IN → LegalProvision → PART\_OF → LegalDocument  | rcq\_11  |


대표조회
MATCH (c:AdvertisementClaim)\-\[:INDICATES\_RISK\_OF\]\-\>(v:ViolationType)
      \-\[:DEFINED\_BY\]\-\>(p:LegalProvision)\-\[:PART\_OF\]\-\>(ld:LegalDocument)
OPTIONAL MATCH (p)\<-\[:EVIDENCE\_FROM\]\-(ev:Evidence)\-\[:CITES\]\-\>(ch:Chunk)
RETURN c.text, v.code, p.provision\_id, ld.title, ev.evidence\_id, ch.chunk\_id, ev.quote;

법령 조항이 실제 색인·원문에서 확인된 경우만 확정하며, CANDIDATE·UNVERIFIED 관계는 법적 근거로 사용하지 않는다. INDICATES\_RISK\_OF는 위험 후보이고, 심의 확정은 ReviewDecision → DETERMINES → ViolationType로 구분한다.

**8\. Neo4j 물리 모델 매핑 예시**
Neo4j에서는 온톨로지 클래스를 라벨로, 관계를 방향이 있는 타입으로 매핑한다. 아래는 현재 저장소의 법령 시드와 코드 제약을 반영한 최소 매핑이다.


**8-1. 법령·위반 유형 시드 적재**
data/ontology\_validation/ontology\_cypher/seed\_legal.cypher의 실제 구조는 다음과 같다.

MERGE (law:LegalDocument {source\_id: \$source\_id})
SET law \+= \$law
WITH law
UNWIND \$rows AS row
MERGE (p:LegalProvision {provision\_id: row.provision.provision\_id})
SET p \+= row.provision
MERGE (v:ViolationType {
  code: row.violation.code,
  rule\_version: row.violation.rule\_version
})
SET v \+= row.violation
MERGE (e:Evidence {evidence\_id: row.evidence.evidence\_id})
SET e \+= row.evidence
MERGE (p)\-\[:PART\_OF\]\-\>(law)
MERGE (e)\-\[:EVIDENCE\_FROM\]\-\>(p)
MERGE (v)\-\[r:DEFINED\_BY\]\-\>(p)
SET r.evidence\_id \= row.evidence.evidence\_id,
    r.effective\_from \= row.provision.effective\_from,
    r.assertion\_type \= '법령 규칙'
RETURN count(\*) AS law\_rows\_loaded;


**8-2. 법령·위반 유형 시드 적재**

| 질문  | 실제 경로  | 검증 쿼리  |
| :---- | :---- | :---- |
| Company  | Company {company\_id}, LCNS\_NO 보존  | Company \-\[:MANUFACTURES\]-\> Product  |
| Product    | Product {product\_id}, report\_no 보존  | Product \-\[:CONTAINS\]-\> ProductIngredient  |
| ProductIngredient  | (product\_id, ingredient\_occurrence\_id)  | ProductIngredient \-\[:REFERS\_TO\]-\> Ingredient  |
| Ingredient  | Ingredient {ingredient\_id}; 원료명 단독 유일키 금지  | Ingredient \-\[:HAS\_CLAIM\]-\> FunctionalClaim  |
| FunctionalClaim  | FunctionalClaim {claim\_id}; recognition\_no 비유일  | FunctionalClaim \-\[:ALLOWS\]-\> AllowedPhrase  |
| Advertisement  | Advertisement {advertisement\_id}  | Advertisement \-\[:HAS\_CLAIM\]-\> AdvertisementClaim  |
| AdvertisementClaim  | AdvertisementClaim {claim\_id}  | AdvertisementClaim \-\[:INDICATES\_RISK\_OF\]-\> ViolationType  |
| ViolationType  | {code, rule\_version} 복합 식별  | ViolationType \-\[:DEFINED\_BY\]-\> LegalProvision  |
| LegalProvision  | LegalProvision {provision\_id} \= document\_id:chunk\_id  | LegalProvision \-\[:PART\_OF\]-\> LegalDocument  |
| LegalDocument  | LegalDocument {source\_id}  | 법령 문서 버전·시행일 보존  |
| Evidence  | Evidence {evidence\_id}  | Evidence \-\[:EVIDENCE\_FROM\]-\> LegalProvision/LegalDocument, Evidence \-\[:CITES\]-\> Chunk  |
| ReviewDecision  | (review\_id, version) 참조 모델  | ReviewDecision \-\[:DETERMINES\]-\> ViolationType, SUPPORTED\_BY \-\> Evidence  |

주의: ViolationType은 code \+ rule\_version, LegalProvision은 document\_id:chunk\_id를 사용한다. PROHIBITS는 사용하지 않으며, Evidence → LegalDocument는 조항을 특정할 수 없을 때만 허용한다. 원료명·인정번호는 단독 유일키로 사용하지 않는다.

**9\. 품질 검증·논리 일관성·변경 관리**
\- 의미 관계에는 evidence\_id, source\_chunk\_id, locator 및 검토 상태를 가능한 한 보존한다.
\- source\_confirmed, system\_candidate, pending을 구분한다.
\- 원문 조항이 없으면 인용 속성만 남기고 조항 노드를 만들지 않는다.
\- 백엔드 원장 정본은 docs/ERD\_v0.6.dbml 및 src/backend/app/reviews/schemas.py에 둔다.
\- 본 문서의 관계·식별 규칙은 최신 그래프 스키마 → common.py → 파서·매퍼 → 시드·마이그레이션·CQ 순으로 갱신한다.

| 검증 ID  | 검증 내용  | 인수 조건  | 결과/증빙  |
| :---- | :---- | :---- | :---- |
| **VAL-01**  | 제품·업체 필수 식별자  | PRDLST\_REPORT\_NO, LCNS\_NO 누락·비정상 중복 없음  | 원본 필드·스키마 기준 확인; 별도 자동검증 필요  |
| **VAL-02**  | 중복·복합키 검증  | ViolationType은 code \+ rule\_version; 인정번호·처분번호 단독 PK 금지  | 부분 실패: seed 테스트 3건 실패, 별표 1 (1, 아) 원문 매핑 누락  |
| **VAL-03**  | 식품유형 의미 분리  | product\_category와 PRDLST\_DCNM 혼용 0건  | 매퍼·스키마 필드 분리 확인  |
| **VAL-04**  | 관계 방향·카디널리티  | common.py의 RELATION\_ENDPOINTS 위반 0건  | PASS: 38건 (test\_relation\_endpoints.py)  |
| **VAL-05**  | 법적 근거 추적  | DEFINED\_BY, GROUNDED\_IN, PART\_OF가 실제 조항·문서와 연결  | 법령 ID·후보 guard 테스트 통과; seed 매핑 실패 건 보완 필요   |
| **VAL-06**  | CQ 답변 가능성  | CQ-01\~CQ-10에 그래프 경로와 검증 쿼리 존재  | 쿼리 파일 존재; Neo4j 환경변수 미설정으로 실행 미완료   |
| **VAL-07**  | 심의 결과 구분  | AI 심의·법무 검토·후속 업무를 별도 참조 모델로 관리  | ERD\_v0.6.dbml, reviews/schemas.py 대조  |
| **VAL-08**  | 법령 버전 관리  | 법령·고시에 source\_id, 시행일·유효기간·버전 정보 존재  | 법령 파서·인덱스 테스트 통과; seed 매핑 실패 건 별도  |
| **VAL-09**  | 재심의 이력 보존  | ReviewRun과 (review\_id, version) 판단 이력 추적 가능  | ERD의 reports.version, review\_runs 구조 확인  |
| **VAL-10**  | 판단 근거 연결  | 근거가 필요한 관계에 Evidence, source\_chunk\_id, locator, quote 연결  | Evidence 계약·법적 후보 guard 테스트 통과  |


변경 시 최신 스키마 → common.py → 파서·매퍼 → seed/migration → CQ·그래프 수량 순으로 재검증하고, 버전·기준일·관계 방향·마이그레이션 여부·검증 결과를 기록한다.

**10\. 작성·제출 체크리스트**
도메인 범위·이해관계자·제외 범위 정의
☑ CQ 10개 이상 및 각 질문의 그래프 경로
☑ 데이터 출처·라이선스·접근권한·EDA
☑ 엔터티 클래스·식별자·속성·예시
☑ 관계 타입·방향·카디널리티·유효기간
☑ 동의어·상하위·예외·개인정보 처리
☑ S-P-O 5개 이상과 출처 문장 매핑
☑ Multi-hop 추론 사례 및 근거 추적
☑ 금지 관계·논리 일관성·필수 속성 검증
☑ Neo4j 매핑·제약조건 및 다음 산출물 연계
☑ 온톨로지 버전·검토자·변경 이력·승인

**11\. 검토·수정 이력**

| 일자  | 버전  | 검토자  | 지적사항  | 조치/증빙  | 승인  |
| :---- | :---- | :---- | :---- | :---- | :---- |
| **2026-11-24**  | v0.1  | 김수민  | 핵심 용어 문서를 설계서 형식으로 재구성  | CQ, 클래스, 관계, 트리플, 추론 경로 작성  | □  |
| **2026-11-26**  | v1.0  | 김수민  | 온톨로지 시각화, 개체·관계 정의의 일관성, 실제 법령 기반 트리플 매핑 및 CQ 검증 결과  | ontolog\_diagram 제출, 실제 법령 기반으로 수정  | □  |
| **2026-11-27**  | v1.1  | 김수민  | 개체-관계 불일치, 검증자료 필요  |   |   |
| **2026-12-05**  | v1.2  | 김유건  | 최신 온롤로지 관계 정의 반영  | 관계 정의, Neo4j 예시, Multihop 추론 시나리오, S-P-O 트리플   | □  |




~~~~~

</details>
