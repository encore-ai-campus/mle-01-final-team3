# Aura CQ 결과 원문·정답 검수 (2026-12-14)

## 최종 상태 (2026-12-14, Aura 반영 후)

- 대상: Aura 데이터베이스 `9ce17d97`, 실데이터 CQ 10개. 사용자 승인 후 오답 근거 Evidence 6개, `HAS_CLAIM` 관계 3개와 관련 개체 5개를 백업하고 로컬 `core`와 Aura에서 정리했다. 아래 **1차 조회**는 수정 전 기록이며, 현재 상태는 [Aura 반영 후 재조회](../../output/cq_review_2026-12-14/aura_after_fix/manifest.json)를 기준으로 한다.
- **원문 출처 대조와 CQ 정답 검수: 완료.** 수정 후 Aura의 출처 청크 6,649개를 모두 확인했다. 후보 관계 133건은 AI 대조 후 사용자가 승인했고, 잘못 연결된 근거와 기능성 관계를 정리한 뒤 CQ 10개를 재조회했다. 체크리스트 5번의 완료 근거는 문서 끝의 [체크리스트 5번 상태](#체크리스트-5번-상태)에 정리했다.
- 수정 후 Aura 결과는 노드 **41,540개**, 관계 **46,665개**다. CQ03은 **1,258행**, CQ05b는 **1,073행**, CQ12는 **3,030행**이며 나머지 CQ 행 수는 아래 1차 조회와 같다. 그래프의 후보 관계 `status`는 CANDIDATE로 유지한다. 사람의 검수 승인이 모든 후보 관계를 DB에서 CONFIRMED로 승격했다는 뜻은 아니다.
- 이 문서는 각 조회 시점의 스냅샷을 함께 보존한다. 이후 Aura가 변경되면 결과를 다시 내보내 대조한다.

## 1차 조회와 당시 판정 (Aura 수정 전)

수정 전 전체 결과와 각 Cypher/결과 SHA-256은 [`aura_corrected/manifest.json`](../../output/cq_review_2026-12-14/aura_corrected/manifest.json)에 있다. 당시 노드 41,551개, 관계 46,686개였다. 로컬 `core`의 수정 전 결과는 [`local_core_corrected`](../../output/cq_review_2026-12-14/local_core_corrected)에 있다. **아래 표의 행 수와 미검수 표시는 1차 시점 값이다.**

| CQ | Aura 결과 행 | 원문·결과 검수 요약 |
| --- | ---: | --- |
| CQ01 광고 문구 → 위반 위험 | 76 | 인용 76/76 원문 일치. 관계 중 72개는 CANDIDATE. |
| CQ02 질병 관련 문구 | 24 | 문구·인용의 해당 청크 존재 및 문자열 일치. 전부 CANDIDATE. |
| CQ03 광고 문구 대 기능성 문구 | 1,260 | `CONTAINS` 기반 문자열 비교 결과. 867개 고유 행, 393개 중복 행. 법적 의미의 정답을 판정한 결과가 아니다. |
| CQ05 제품 원재료 | 301 | 원재료 관계 3,173개 전체 표시. 각 원재료명과 제품명 3,173/3,173건 원문 일치, 품목보고번호가 있는 3,170건도 일치. 관계 상태는 전부 CANDIDATE. |
| CQ05b 원재료 기능성 | 1,076 | 1,073개 CONFIRMED 결과의 기능성 문구가 현행 매퍼의 원문 추출값과 일치. 비정형 출처 3건은 CANDIDATE. |
| CQ07 위반 유형 → 법령 조항 | 64 | 출처 ID 64/64 존재. 법 제8조 제1항 각호를 가리키는 35건은 코드 번호와 호 번호 일치. 나머지 별표 29건의 의미 검수는 별도 필요. |
| CQ11 처분 다중 경로 | 5,224 | 업체명·처분명 각 5,224/5,224건 해당 원문에 존재. 경로의 두 관계 모두 CONFIRMED. |
| CQ12 출처 추적 | 3,036 | 청크 연결은 존재. 근거 문자열 중 2,412건은 원문에 문자 그대로 나타나지 않으며 아래 유형별 구분 참조. |
| CQ13 제품 → 기능성 다중 경로 | 95 | `REFERS_TO` 고유 관계 51개는 전부 CANDIDATE. 동일 원재료·기능성 ID 쌍 1,076개는 로컬과 Aura에서 일치. |
| CQ14 사례 → 분류 → 법령 | 18 | 분류 관계 11개 중 10개 CANDIDATE, 1개 CONFIRMED. 11개 인용 모두 원문에 존재. |

[`aura_corrected_source_audit/summary.json`](../../output/cq_review_2026-12-14/aura_corrected_source_audit/summary.json)의 출처 ID 6,651개는 모두 청킹 파일에서 찾았다. 이 숫자는 서로 다른 청크 ID 수이며 CQ 결과 행 수와 다르다. CQ01의 직접 인용은 76/76개 원문과 일치한다.

CQ12의 문자 불일치 2,412건 중 2,330건은 `원료 → 대상` 형태로 만든 복합 표기다. 이 문구 전체가 원문 문장은 아니지만, 각 건의 적어도 한쪽 명칭은 인용된 청크에 존재한다(양쪽 1,509건, 오른쪽만 820건, 왼쪽만 1건). 나머지 82건은 법령 인용 표기의 축약·정규화 차이로, 공백·문자 정규화 후 47건이 맞고 35건은 조문 번호가 원문에 있다. **82건 모두를 원문 그대로의 직접 인용으로 간주해서는 안 된다.** 세부 행은 [`cq12_evidence_details.jsonl`](../../output/cq_review_2026-12-14/aura_9ce17d97/cq12_evidence_details.jsonl)에 있다.

## CQ 질의 수정 및 재조회

- [`rcq_05_product_ingredients.cypher`](../../data/ontology_validation/ontology_cypher/real_data/rcq_05_product_ingredients.cypher): `[..10]` 제한으로 157개 제품의 원재료 관계 1,109개가 결과 목록에서 빠졌다. 정렬 후 전체 목록을 반환하도록 수정했다. 변경된 Cypher로 로컬과 Aura를 모두 재조회해 Aura의 301개 제품에 3,173개 원재료가 표시됨을 확인했다.
- [`rcq_07_violation_provision_source.cypher`](../../data/ontology_validation/ontology_cypher/real_data/rcq_07_violation_provision_source.cypher): `Chunk.notice_no`만 읽어서 법령 번호 64개가 모두 비어 있었다. 연결된 `LegalDocument.promulgation_no`와 `effective_from`을 보조값으로 읽도록 수정했다. 재조회 시 번호 64/64개가 채워졌다.
- 이 두 CQ 질의 변경은 저장소의 조회 파일만 바꿨다. 이후 승인받은 오답 항목의 Aura 수정은 [Aura 반영](#aura-반영-2026-12-14-사용자-승인-후)에 별도로 기록했다.

## 로컬과 Aura 대조

- CQ01은 Aura에 CONFIRMED 결과 2행이 더 있다. 문구는 `면역력 강화`, `피로회복`이며 둘 다 Aura의 출처 청크에 있고 인용문도 원문과 일치한다. 로컬에 없는 이유와 기준 데이터 갱신 여부는 별도 판단이 필요하다.
- CQ03·CQ05b·CQ13의 행 차이는 원재료 ID 11개에 연결된 `Ingredient.name` 표시값 차이로 설명된다. 관계 및 원재료·기능성 ID 쌍은 동일하다. Aura 이름은 인정번호 접미사가 빠져 있고 로컬은 이를 보존한다. [`ingredient_name_drift.csv`](../../output/cq_review_2026-12-14/ingredient_name_drift.csv)에 대조를 남겼다. 현재 적재 매퍼는 원천 이름을 보존하므로, 어느 표시 정책을 채택할지 정한 뒤에만 DB 수정을 검토해야 한다.
- 이외 CQ의 결과 행은 로컬과 Aura가 일치했다. 데이터베이스 전체 노드·관계 수는 각각 달라서 결과 행의 일치가 DB 전체의 동일성을 뜻하지는 않는다.

## 1차 조회 당시 미해결 항목

[`candidate_relationships.csv`](cq_aura_review_2026-12-14/candidate_relationships.csv)에 의미 검수 대상 **고유 후보 관계 133개**를 기록했다: 광고 문구 → 위반 위험 72개, 원재료 매핑 51개, 사례 분류 10개. 133건 모두 기록된 인용문은 지정된 원문 청크에 존재했다. 당시 위험 관계 72건 중 60건은 **인용문 안에 해당 광고 문구가 없어** 인용문 일치만으로 관계를 확정할 수 없었다. 원재료 매핑은 `exact_name` 34, `recognition_no` 11, `base_name` 4, `outer_name` 2건이다. 이후 원문 청크 전체를 대조하고 사용자 승인을 검수표에 기록했다.

이 133건은 우선 의미 판정이 필요한 관계 목록이며, CQ의 모든 CANDIDATE 행을 나열한 것은 아니다. 특히 CQ05의 원재료 관계 3,173개는 원문 필드 문자열 일치까지 확인했으나 관계 상태가 CANDIDATE다. CQ12의 합성 인용과 CQ03의 문자열 비교는 그 자체로 법적 정답이 아니다. 당시에는 후보 관계 판정, CQ12 합성 근거의 구분, CQ07 별표 29건의 대조, 비정형 출처 3건의 확인과 재조회가 남아 있었다. 아래 2차 판정과 DB 반영 기록에 처리 결과를 적었다.

1차 조회 단계에서는 Aura를 수정하지 않았다. 이후 오답 항목을 확정하고 사용자 승인 후 Aura에 반영했다.

## 2차 판정 (2026-12-14 후속)

### 후보 관계 133건

[`ai_first_pass.csv`](cq_aura_review_2026-12-14/ai_first_pass.csv)를 `scripts/review_cq_candidate_relations.py`로 다시 생성했다(DB 미접속).

| 판정 | 건수 | 의미 |
| --- | ---: | --- |
| SOURCE_SUPPORTED | 114 | 원문·매핑 규칙으로 관계가 지지됨 |
| SOURCE_SUPPORTED_ITEM_LEVEL | 19 | 사례 청크의 **단일 광고 항목**(`1. 제목광고 : ...`)에 문구 목록과 복수 위반 근거가 함께 적힘. 근거는 항목 전체에 적용되며 문구별 배분은 원문에 없음 |
| HOLD | 0 | — |

- 위험 관계 60건(인용문에 문구 없음): 60건 모두 지정 청크 전체에 문구와 대상 위반 근거가 함께 있다. 문제는 저장된 인용문이 근거 줄만 잘라 담은 것이며 관계 자체의 오류는 아니다.
- 133건의 관계 자체에는 Aura 수정이 필요하지 않았다(`aura_change_required=NO`). 이후 사용자 승인 기록을 검수표에 남겼고, DB의 관계 상태는 CANDIDATE로 유지했다.

### CQ12 법령명 오연결 3건

식품표시광고법 시행령 [별표 1]의 `다./라. 제2조 각 호의 사항...` 줄에서, 바로 위 `4) 「수입식품안전관리 특별법」 제5조...` 줄의 법령명이 이어붙어 `수입식품안전관리 특별법 제2조`(정의 조항)로 연결됐다. 이 `제2조`가 가리키는 법령은 원문만으로 확정하지 않았다.

| Evidence | 인용 청크 | 상태 |
| --- | --- | --- |
| `ev:rel:part_of:f32c7bd98edadb61:PG015:S0025:c04` | f32c7bd98edadb61:PG015:S0025 | CANDIDATE |
| `ev:rel:part_of:f32c7bd98edadb61:PG076:S0204:c04` | f32c7bd98edadb61:PG076:S0204 | CANDIDATE |
| `ev:rel:part_of:fdb75433e5ba9e14:PG011:S0054:c04` | fdb75433e5ba9e14:PG011:S0054 | CANDIDATE |

- 읽기 전용 조회 결과([`cq12_wrong_law_impact_aura_readonly.json`](../../output/cq_review_2026-12-14/cq12_wrong_law_impact_aura_readonly.json)): 세 Evidence는 각각 `ASSERTS`(조항)·`OBJECT`(법령)·`CITES`(청크) 3개 관계만 가지며, 이 조항-법령 `PART_OF`의 Evidence는 이 3개뿐이다. 청크와 조항의 직접 연결은 없다.
- 재발 방지: `legal_parser.parse_citations`가 별표의 새 가나다 항목을 넘어 법령명을 잇지 않도록 이미 수정했고 테스트(`test_law_name_does_not_cross_lettered_annex_item`)를 추가했다.
- 같은 검사에서 표시된 나머지 법령 줄(방문판매법 제38조 준용 문단 등)은 원문상 해당 법령이 맞아 오류가 아니다.
- **당시 Aura 변경안(이후 승인·실행):** 위 Evidence 3개를 백업 후 `DETACH DELETE`하고 조항·법령 노드는 남겼다. 실행 결과는 아래 Aura 반영 절에 있다.

### CQ07 별표 29건

`scripts/review_cq07_annex.py`(DB 미접속)로 위반 코드의 호 번호·목 글자와 연결된 시행령 [별표 1] 행을 대조했다. **29/29 일치**([`cq07_annex_review.csv`](cq_aura_review_2026-12-14/cq07_annex_review.csv)). 예: `4-라` → R021 `라. 제2조 각 호의 사항을 ... 기능ㆍ작용ㆍ효과ㆍ효능에 관하여 표현하는 표시ㆍ광고`. Aura 수정 불필요.

### CQ05b 비정형 출처 3건

읽기 전용 조회([`cq05b_candidate_aura_readonly.json`](../../output/cq_review_2026-12-14/cq05b_candidate_aura_readonly.json)) 결과 세 관계 모두 모델 추출 CANDIDATE이며, **인정 기능성이 아니다.**

| 원료 | 기능성 | 출처 | 판정 |
| --- | --- | --- | --- |
| `B(기능성 원재료 또는 성분)` | 기능성에 도움을 줄 수 있다고 알려진 | b0936351581da6bb:PG003:S0032 (지침의 표시 예시문) | 오답: 예시문의 자리 표시자이며 실제 원료가 아님 |
| `ㄴ-아르기닌` (OCR, L-아르기닌) | 면역기능 강화 | fc1959b68d6d1e90:PG045:S0114 (부당광고 사례집) | 오답: 위반 사례의 광고 문구이며 인정 기능성이 아님 |
| `ㄴ-아르기닌` | 혈액순환 도움 | 같은 청크 | 오답: 같은 사유 |

- [`rcq_05b_ingredient_function.cypher`](../../data/ontology_validation/ontology_cypher/real_data/rcq_05b_ingredient_function.cypher)를 `r.status = 'CONFIRMED'`만 보도록 고쳤다(저장소 파일만 변경). Aura 읽기 전용 재조회 결과 1,076 → **1,073행**이다.
- **당시 Aura 변경안(이후 승인·실행):** 위 `HAS_CLAIM` 관계 3개와 그 Evidence를 백업 후 삭제하고 관련 개체 5개를 정리했다. 재적재 방지를 위해 제외 목록에도 추가했다. 실행 결과는 아래 Aura 반영 절에 있다.

### 로컬 core 반영 (2026-12-14)

사용자 요청에 따라 위 두 변경안을 **로컬 `core`에 먼저** 반영했다. 이 단계에서는 Aura를 변경하지 않았고, 이후 승인받아 동일한 정리 작업을 Aura에 적용했다.

- 도구: `scripts/apply_cq_review_fixes.py`. 기본 실행은 범위 확인과 백업만 하고, `--apply`일 때 한 트랜잭션으로 지운다. Aura는 `--confirm-aura`가 추가로 필요하다.
- 범위 확인: Evidence 6개(CQ12 PART_OF 3, CQ05b HAS_CLAIM 3), HAS_CLAIM 관계 3개, 연결이 이 관계뿐인 개체 5개(원료 2, 기능성 3). 다른 연결은 없었고, 실행 중인 다른 트랜잭션도 없었다.
- 백업: `output/cq_review_backups/core_apply_2026-12-14.json`(속성·연결 정보). 실행 후 대상 잔여 0개.
- 재적재 방지: 개체 5개를 [`cq_review_exclusions_2026-12-14.csv`](cq_review_exclusions_2026-12-14.csv)에 기록했고, 로더 `--entity-exclusions`가 판정표 여러 개를 받도록 고쳤다. 건식 적재 결과 제외 개체 264개(259+5), 입력 오류 0건. CQ12의 PART_OF 근거 3개는 관계 근거라 이 목록으로 막지 않으며, 수정된 인용 파서로 추출을 다시 해야 재생성되지 않는다.

로컬 `core` 재조회([`local_core_after_fix`](../../output/cq_review_2026-12-14/local_core_after_fix/manifest.json)):

| CQ | 반영 전 | 반영 후 | 차이 설명 |
| --- | ---: | ---: | --- |
| CQ03 | 1,260 | 1,258 | `ㄴ-아르기닌`의 광고 문구 2개를 인정 기능성처럼 대조하던 행 제거 |
| CQ05b | 1,076 | 1,073 | 오답 관계 3개 제거(조회 파일의 CONFIRMED 조건과 같은 결과) |
| CQ12 | 3,036 | 3,030 | 오답 근거 6개 제거, `수입식품안전관리 특별법 제2조` 오연결 0건 |
| 나머지 7개 | — | 변화 없음 | — |

- 출처 청크 ID 6,649/6,649개 확인. 문자 그대로 일치하지 않는 CQ12 근거 표시는 2,412 → 2,409건(앞서 유형별로 설명한 합성 표기·법령 표기 정규화).
- 고립 노드: 157개, 허용 목록 밖 0개, 변화 없음.

### Aura 반영 (2026-12-14, 사용자 승인 후)

같은 스크립트로 Aura `9ce17d97`에 적용했다(`--apply --confirm-aura`). 실행 전 다른 트랜잭션이 없었고 범위가 로컬과 같았다(Evidence 6, HAS_CLAIM 3, 개체 5). 백업은 `output/cq_review_backups/aura_apply_2026-12-14.json`, 실행 후 대상 잔여 0개다. 노드 41,551 → 41,540개, 관계 46,686 → 46,665개.

Aura 재조회([`aura_after_fix`](../../output/cq_review_2026-12-14/aura_after_fix/manifest.json)):

| CQ | 반영 전 | 반영 후 | 로컬 core |
| --- | ---: | ---: | ---: |
| CQ01 | 76 | 76 | 74 |
| CQ03 | 1,260 | 1,258 | 1,258 |
| CQ05b | 1,076 | 1,073 | 1,073 |
| CQ12 | 3,036 | 3,030 | 3,030 |
| 나머지 6개 | — | 변화 없음 | Aura와 같음 |

- 바뀐 행은 지운 항목에 해당하는 행뿐이다: CQ03 2행, CQ05b 3행, CQ12 6행 제거, 추가 0행. CQ12는 앞선 내보내기 이후 조회 열 이름이 바뀌어, 두 결과에 공통인 열로 비교했다.
- CQ01의 2행 차이는 앞서 설명한 Aura 전용 CONFIRMED 결과다(이번 변경과 무관).
- 출처 청크 ID 6,649/6,649개 확인. 고립 노드 157개, 허용 목록 밖 0개.

### 후보 관계 133건 사람 승인 (2026-12-14)

사용자(`als00als`)가 AI 판정 133건을 모두 승인했다. [`candidate_relationships.csv`](cq_aura_review_2026-12-14/candidate_relationships.csv)의 `review_decision`·`review_reason`·`reviewer`·`reviewed_at`에 기록했다: `ACCEPT` 114건, `ACCEPT_ITEM_LEVEL` 19건(근거가 광고 항목 전체에 적용되고 문구별 배분은 원문에 없음).

- 이 승인은 검수 기록이다. 그래프 관계의 `status`는 CANDIDATE 그대로이며, DB에서 CONFIRMED로 올리는 작업은 하지 않았다.

### 체크리스트 5번 상태

CQ 10개의 원문 출처 대조, 후보 관계 정답 검수·승인, 오답 수정(로컬·Aura)과 재조회가 끝났다. **“CQ 결과의 원문 및 정답 검수”는 완료로 표시할 수 있다.** 단, CQ03의 문자열 비교와 CQ12의 합성 표기는 법적 정답 판정이 아니라 조회 방식의 특성으로 기록해 둔다.
