# Neo4j 그래프 스키마 설계서 v1.2

> **이전 판(2026-12-02 로컬 `kgeval` 기준).** 평가셋과 Aura 적재 범위의 현행 해석은 [v2.0](./Neo4j_그래프_스키마_설계서v2.0.md)을 먼저 확인한다. 아래 수량·CQ 검증 결과를 2026-12-04 팀 Aura의 결과로 인용하지 않는다.

- 기준일: 2026-12-02 (v1.2 초판 2026-12-01, v1.1: 2026-11-27)
- v1.2 변경: 관계 명칭·방향을 온톨로지 v1.1 §5와 일치시킴, 실제 그래프 구조도(§3.5)·명칭 대조표(§3.4) 추가, 누락 관계 추가, §7 예시 방향 수정
- 범위: 규정 그래프 + 심의 절차 그래프
- 상태: 논리 설계 확정, **로컬 Neo4j 2026.10.2 실행 검증 완료**(§8). 팀 Aura 운영 DB 전수 적재는 남음
- 우선 기준: `[도메인온톨로지] MLE_도메인_온톨로지_설계서_v1.1.pdf`, 최신 백엔드 검토 흐름 v5.2, 팀 합의 흐름도

> (v1.1 작성 당시 기록 — §9에서 해소) `data/data_chunking_v2`의 대용량 본체는 당시 `structured_chunks-001.jsonl.crdownload` 상태였다. 따라서 이 문서는 v2의 `chunk_schema.json`·`chunking_quality_log.jsonl`, 작업공간에 동기화된 구조화 청크, EDA 및 최신 백엔드 문서를 대조해 작성했다. 현재 청크 기준과 실행 검증은 §8을 본다.

## 1. 설계 원칙

1. `document_id`, `chunk_id`, `parent_id` 계층과 `PRDLST_REPORT_NO`, `LCNS_NO` 조인은 원본 키로 확인되는 관계로만 적재한다.
2. 광고 표현–위반 유형–법령 조항, 원재료–기능성–제품 등의 의미 관계는 원문 추출·검증 후에만 적재한다. 공출현·문자열 유사성은 확정 근거가 아니다.
3. 모든 의미 엣지는 `Evidence`를 통해 `source_chunk_id`, 원문 인용, 검증 상태를 보존한다.
4. 확정되지 않은 키에는 uniqueness constraint를 걸지 않는다.
5. 온톨로지 v1.1 명칭을 우선한다. v0.1 초안의 후보 명칭은 별칭 또는 마이그레이션 대상으로만 취급한다.

## 2. 데이터 검증 결과와 예외

| 항목 | 확인 결과 | 스키마 반영 |
|---|---|---|
| v2 청크 품질 | 2,256,998 chunks, 453 documents, duplicate `chunk_id` 0, invalid reference 0, empty text 0, ID rewrite 512 | v2 본체 완전 수신 후 재검증 |
| 문서–청크 계층 | `document_id`, `chunk_id`, `parent_id` 제공 | `Document-[:HAS_CHUNK]->Chunk`, `Chunk-[:CHILD_OF]->Chunk` |
| C002–I1250 | `PRDLST_REPORT_NO` 공통 1,087,872건, 한쪽만 존재 175건 | `MATCHED`, `C002_ONLY`, `I1250_ONLY` 상태 저장 |
| 제품–업체 | `PRDLST_REPORT_NO` 제품 키, `LCNS_NO` 업체 연결 필드 | 키 일치분만 `MANUFACTURES` |
| 식품원료 | 공식 고유키 확인 불가 | 원료명 단독 uniqueness 금지 |
| 위반사례 | `;;` 중복 존재 | 단독 키 금지, 사건 수와 청크 수 분리 |
| 기능성 인정 | 인정번호 중복 가능 | 인정번호 단독 uniqueness 금지 |

## 3. 공통 노드·근거 모델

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

### 원본 키 관계와 생성 관계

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

### 3.3 Evidence 관련 엣지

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

### 3.4 관계 명칭·방향 대조표 (v1.2)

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

### 3.5 실제 그래프 구조도 (v1.2)

가상 샘플 구조도(`output/ontology_diagram.*`, 2026-11-26)를 대체한다. 아래 구조도는 **실제로 적재한 측정 그래프(로컬 Neo4j `kgeval`, 2026-12-02)**에서 라벨·관계 개수를 직접 세어 그린 것이다(`scripts/export_graph_structure.py`). 관계 이름·방향은 §3.4 대조표(= `common.RELATION_ENDPOINTS`)와 같고, 측정 그래프의 실제 관계 31종(주어·관계·목적어 조합)이 모두 이 표 안에 있다(표 밖 관계 0).

- 실선: 측정 그래프에 실제로 있는 관계(개수 표시)
- 점선: 스키마에는 있으나 측정 그래프에 없는 관계 — 백엔드 원장 참조(심의 4종), 검증 후 생성(`ALLOWS`; `REFERS_TO`는 2026-12-02 규칙 매핑으로 생성되어 실선으로 바뀜), 광고 원문(`Advertisement`, 평가 샘플은 Aura에 따로 적재), 사례집 조항 근거(`Case -GROUNDED_IN->`, 사례집 원문에 조항 표기가 거의 없음)
- `ASSERTS`·`OBJECT`(도메인 노드 ↔ `Evidence`)는 모든 라벨에 걸려 `Evidence` 상자에 합계로 적었다: `(주어)-[:ASSERTS]->(Evidence)-[:OBJECT]->(목적어)`.

![실제 그래프 구조도](./images/graph_structure_kgeval.png)

그림 파일: [`images/graph_structure_kgeval.png`](./images/graph_structure_kgeval.png)(발표용 고해상도), [`.svg`](./images/graph_structure_kgeval.svg), 원본 Mermaid [`.mmd`](./images/graph_structure_kgeval.mmd), 개수 원본 [`.json`](./images/graph_structure_kgeval.json).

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

## 4. 규정 그래프

핵심 경로는 `Advertisement → AdvertisementClaim → ViolationType → LegalProvision → LegalDocument`이다. 제품 확인이 필요한 경우 `Product → Ingredient → FunctionalClaim → AllowedPhrase`를 추가로 탐색한다.

`C002`의 `ETC_RAWMTRL_NM`에 원료명이 있다고 해서 그것이 표준 원료 ID라는 뜻은 아니다. 공식 키가 확인되기 전에는 `surface_name`과 `source_chunk_id`만 보존하고, 원료명 단독 고유 제약이나 자동 병합을 하지 않는다.

## 5. 심의 절차 그래프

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

## 6. 키·제약조건·인덱스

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

## 7. 적재·조회 Cypher 예시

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

## 8. Neo4j 실행 검증 상태

> **v1.2 갱신(2026-12-02):** 로컬 Neo4j 2026.10.2 Enterprise에서 실행 검증했다. 측정 DB는 `kgeval`(최신 청크·추출로 새로 적재, 노드 51,618·관계 90,443)이고, 픽스처 CQ는 로컬 `neo4j` DB에서 돌렸다. 수치 원본은 [지식 추출·그래프 품질 검증 보고서 v0.1](./지식추출_그래프_품질검증_보고서_v0.1.md) §3.6이다. v1.1 작성 당시(Neo4j 미설치)에는 아래 항목이 모두 미검증이었다.

| 검증 대상 | 상태 | 결과 |
|---|---|---|
| 유일 제약·인덱스 | 검증 완료 | 유일 제약 15개, 인덱스 18개 생성(`SHOW CONSTRAINTS`·`SHOW INDEXES`) |
| 원본 키 계층 적재 | 검증 완료 | `Document -HAS_CHUNK-> Chunk` 100%(9,759 청크) |
| Evidence `source_chunk_id` 추적 | 검증 완료 | `Evidence -CITES-> Chunk` 100%, 도메인 관계·노드 → 원문 Chunk 추적률 100%(위반 유형 시드 근거 포함, 결함 D4 수정) |
| 관계 명칭·방향 | 검증 완료 | 측정 그래프의 관계 31종이 모두 §3.4 대조표 안(§3.5), 방향 위반 0 |
| 픽스처 CQ 10개(스키마 v1.2) | 검증 완료 | 10/10 PASS, PROFILE 계획 [`fixture_cq_profile_plans.md`](../data/data_evaluation/graph_eval/fixture_cq_profile_plans.md). CQ-07 외에는 가상 데이터 |
| 실데이터 CQ 8개 | 검증 완료 | 8/8 PASS, PROFILE 계획 [`cq_profile_plans.md`](../data/data_evaluation/graph_eval/cq_profile_plans.md), 서버 지연 중앙값 2~227ms |
| 광고 심의 멀티홉 Cypher | 픽스처로 검증 | 실제 광고 원문은 Aura 평가 샘플에만 있어 `kgeval` 측정 범위 밖 |
| 팀 Aura 운영 DB 전수 적재 | 미실행 | 로더(`extraction_loader.py --target aura --confirm-aura`)는 EXPLAIN만 통과 |

## 9. 미검증·결정 필요 항목

- ~~v2 본체 수신 후 chunk 수·중복·참조·대표 `source_chunk_id` 재검증.~~ 청크는 `data/data_chunking/text_chunks.jsonl` + 레코드 분할본으로 확정했고, 적재 그래프의 `source_chunk_id`가 모두 실제 Chunk로 되찾아진다(§8).
- ~~온톨로지 v1.1 클래스·관계명과의 최종 대조, v0.1 잔여 명칭 제거.~~ v1.2에서 완료(§3.4). 남은 일: 온톨로지 PDF 예시의 PROHIBITS·decision-INDICATES_RISK_OF를 온톨로지 다음 판에서 수정.
- `DSPSDTLS_SEQ` 중복의 사건 식별 규칙 확정. 사례집 청크 수를 사건 수로 사용하지 않음.
- 기능성 인정번호 중복 원인 확인 후 복합키 결정.
- 의미 관계 추출·법무 검수와 `verification_status` 전이 확정.
- 백엔드 `Review`·`ReviewRun`·`Report`·`LegalOpinion` 중복 적재 여부 결정.
- ~~표준 원료 매핑 생성 규칙(D6)~~ 구현 완료(2026-12-02, [품질검증 보고서 §3.8](./지식추출_그래프_품질검증_보고서_v0.1.md)). 남은 일: 매핑 1,558건 검수, 애매 160건 해소 규칙, 공식 인정번호가 있는 원재료 처리(D8).
- 팀 Aura 운영 DB 전수 적재와 그곳에서의 CQ 재실행.
- 벡터 인덱스: **Neo4j 벡터 인덱스는 만들지 않는다. 벡터 검색은 pgvector로 한다**(팀 결정 2026-12-02). 임베딩 모델 KURE-v1(1024차원, 코사인)은 [벡터 검색 설계 v0.2](./벡터_검색_설계_v0.2.md)에서 확정했고, pgvector 컬럼은 `vector(1024)`·코사인 거리로 맞춘다. 공유 DB 구성은 [공유DB_GCP_VM_pgvector](./공유DB_GCP_VM_pgvector.md). 그래프와 벡터 검색 결과는 `chunk_id`로 잇는다(`Chunk.chunk_id` 유일 제약). 전체 재색인과 에이전트 연동은 팀원이 GPU 서버에서 진행한다.
