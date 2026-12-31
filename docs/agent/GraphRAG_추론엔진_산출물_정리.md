# GraphRAG 추론 엔진 및 멀티에이전트 오케스트레이션 엔진 산출물 정리 (2026-12-24)

**평가 기준 4개는 LangGraph 심의 엔진([`src/supervisor/review_graph.py`](../../src/supervisor/review_graph.py))을 중심으로 모두 구현했다.** 세부 수행내용 중 Neo4j GDS 지식 추천과 Streamlit 화면은 서비스 구조에 맞지 않아 채택하지 않았다. 아래에 평가 기준별 소스코드와 근거 문서의 위치, 채택하지 않은 이유를 적었다.

### 실제 실행 검증 현황 (2026-12-22 추가)

| 평가 기준 | 검증 항목 | 상태 | 핵심 결과 | 위치 |
|---|---|---|---|---|
| 2.1 하이브리드 검색 | 새 청크·색인 적용 후 검색 정확도 | 완료 | 기존 78건 Hit@5 0.949 → 0.936 → 0.949 (운영 색인 body-v1, 12-23) | 2.1 실제 실행 검증 |
| 2.1 하이브리드 검색 | 신규 골든셋 검색 정확도(3회 반복) | 완료 | 신규 51건 Hit@5 평균 0.784 (39~41건, 규칙 보완 옵션 끔). 측정 뒤 고친 정답(v3)으로는 0.863 (43~45건) | 2.1 실제 실행 검증 |
| 2.1 하이브리드 검색 | Neo4j 장애 대체·복구 | 완료 | 실제 서비스에서 확인 항목 7개 통과 | 2.1 장애 복구 실제 실행 검증 |
| 2.1 하이브리드 검색 | 검색 방식별 비교 | 완료(12-29) | 운영 검색에서 BM25를 빼면 Hit@5가 기존 5건, 신규 4건 감소. 그래프는 필수 근거의 짝 조항을 채움. 시험한 재순위화 모델은 점수를 낮춤 | 2.1 검색 방식별 비교 |
| 2.1 하이브리드 검색 | 규칙에 걸리지 않는 새 표현 검색 | 탐색적 시험 완료(12-29) | 가상 광고 45건 Hit@5 3회 평균 39.3건. 첫 점수를 본 뒤 정답을 검수함 | 2.1 검색 방식별 비교 |
| 2.2 재검색 루프 | 루프 적용 전후 판정 성능 반복 비교 | 완료 | dev78 3회 반복, 정답 평균 68.3 → 67.0 (판정 개선 효과 없음) | 2.2 실제 실행 검증 |
| 2.2 다중 홉 | 운영 검색에 3홉을 더한 효과 | 완료(12-29) | 기존 78건, 신규 51건 모두 Hit@5·MRR·필수 근거 점수 변화 없음 | 2.2 결론과 한계 |
| 2.2 다중 홉 | 복합 광고(위반 유형 둘 이상)의 다단계 법령 탐색 | 완료(12-29) | 14건 중 모든 위반의 근거를 갖춘 광고 0 → 평균 8건(짝 조항으로 상위 법 조항을 채운 효과). 3홉은 추가 효과 없음. 판정 개선 없음 | 2.2 복합 광고의 다단계 법령 탐색 |
| 2.3 메모리 관리 | 재시도 이어 쓰기 | 완료(12-21) | `run_163` → `run_164` 이어 쓰기 성공 | 2.3 |
| 2.3 메모리 관리 | 사용자 간 문맥 분리, 저장·복구 무결성 | 완료 | PostgreSQL 테스트 9개 통과, 처음 표를 만들 때 동시 접속 교착 발견(12-22) → 수정(12-24) | 2.3 실제 실행 검증 |
| 2.4 LangGraph | 입출력·상태 전이·종료 조건·예외 처리 | 완료 | 테스트 85개 통과, 노드 경로 6가지 확인 | 2.4 실제 실행 검증 |
| 2.4 LangGraph | 독립 평가셋 종단 판정 정확도(실제 판정 모델) | 완료 | 사람 검수 60건, 판정 52/60 (86.7%), 판정·코드 33/60 (55.0%). 2회 모두 같음(검색용 LLM 답은 저장된 같은 답 사용). 측정 뒤 고친 정답으로는 판정·코드 35/60 (58.3%) | 2.4 독립 평가셋 판정 정확도 |
| 세부 수행내용 | 실시간 지식 그래프 시각화, 추론 과정 표시 | 구현 | 심의 화면이 진행 기록으로 조항 탐색 경로를 그림 | 2.5 |

### 남은 과제 (2026-12-30 기준)

| 과제 | 지금까지 확인한 것 | 남은 것 |
|---|---|---|
| 정답 조항을 받고도 틀리는 판정 | 처음 보는 광고 78건에서 놓친 위반 2건이 모두 보존료 광고. 위반은 맞히고 코드만 틀린 11건 중 8건은 정답 조항이 판정 근거에 있었음([측정 문서](../experiments/미사용평가셋_판정측정_2026-12-30.md)) | 보존료 광고와 비슷한 위반 코드를 구분하도록 판정 모델을 보강한 뒤 다시 측정 |
| 검색 변화가 판정에 미치는 영향 | 정상 광고를 포함한 203건에서 운영 옵션(근거 설명, 놓친 조항 보완, 짝 조항 순서)별 판정을 비교함([측정 문서](../experiments/판정_재측정_2026-12-29.md)). 그래프 조건별 판정은 복합 광고 14건에서만 비교했고 개선이 없었음(2.2) | 정상 광고와 단일 위반 광고에서 BM25, 그래프 조건별 판정 비교. 재순위화 모델은 채택하지 않는 것을 추천해 제외 |
| 실제 네트워크 단절 | 없는 주소와 오류 쿼리로 장애를 만들어 대체 검색과 복구를 확인(2.1) | 방화벽 차단처럼 응답 없이 끊기는 상황 재현(급하지 않음) |

### 끝났거나 진행하지 않기로 한 과제 (2026-12-30 확인)

| 과제 | 상태 | 결과 |
|---|---|---|
| 처음 보는 광고의 검색 성능 | 완료(12-30) | 문항과 정답을 먼저 확정한 78건(위반 60, 정상 18)으로 1회 측정. 정답 조항이 판정 근거에 들어간 위반 광고 57/60건(95.0%). 재검색을 켠 조건이고 순위를 본 값이 아니므로 Hit@5와 비교하지 않음([측정 문서](../experiments/미사용평가셋_판정측정_2026-12-30.md)) |
| 답변이 근거에 충실한지 | 측정 완료(12-29), 목표 미달 | 기존 78건의 v2 답변을 RAGAS로 3회 채점한 Faithfulness 평균 0.894(목표 0.90)([KPI 재검증 보고서](../평가/KPI_재검증_보고서.md)) |
| 위반을 적합으로 본 8건 | 원인 분류 완료(12-29) | 판정 모델과 검색 규칙 등이 바뀐 재측정에서 8건 중 6건은 위반으로 맞힘. 같은 60건에서 놓친 위반은 3건(보존료 2건, 소비자 평판 표현 1건)([측정 문서](../experiments/판정_재측정_2026-12-29.md)) |
| 다중 홉의 효과 | 추가 측정 안 함 | 3홉은 기존 78건과 신규 51건의 검색 점수, 복합 광고 14건의 판정을 높이지 못함. 인용 관계도 보강하지 않기로 함(2.2) |

---

## 1. 대표 산출물: LangGraph 심의 엔진

네 가지 평가 기준은 모두 [`src/supervisor/review_graph.py`](../../src/supervisor/review_graph.py)의 심의 흐름 안에서 이어진다.

| 평가 기준 | 엔진에서 연결되는 부분 |
|---|---|
| 벡터 + 그래프 하이브리드 검색 | 검색 노드가 운영 검색기 `neo4j_fused`([`src/retrieval/neo4j_cypher_retriever.py`](../../src/retrieval/neo4j_cypher_retriever.py))를 호출 |
| 검색 결과 재구성·다중 홉 추론 | 보완 검색과 재검색 루프 노드가 3홉 인용 확장([`src/supervisor/review_retry.py`](../../src/supervisor/review_retry.py))을 호출 |
| 메모리 관리 연동 | 단계마다 체크포인터에 상태를 저장하고, 재시도 때 이전 검색 결과를 이어 씀(`reusable_search`) |
| LangGraph 멀티에이전트 | 계획 → 검색 → 보완 검색 → 재검색 루프 → 판정 → 점검을 `StateGraph`로 구성 |

## 2. 평가 기준별 산출물

### 2.1 벡터 검색 + 그래프 DB 하이브리드 검색 (충족)

- 소스코드
  - [`src/retrieval/neo4j_cypher_retriever.py`](../../src/retrieval/neo4j_cypher_retriever.py): neo4j-graphrag의 `VectorCypherRetriever`로 Neo4j 벡터 검색과 그래프 관계 확장을 한 번에 수행. Neo4j 장애 시 기존 검색으로 대체(`SEARCH_NEO4J_FALLBACK`)
  - [`src/retrieval/bm25_retriever.py`](../../src/retrieval/bm25_retriever.py), [`src/retrieval/fusion.py`](../../src/retrieval/fusion.py): 키워드 검색(BM25)과 벡터 검색 결과를 RRF로 합침
  - [`src/retrieval/dense_index.py`](../../src/retrieval/dense_index.py), [`src/retrieval/vector_backend.py`](../../src/retrieval/vector_backend.py): 벡터 색인과 pgvector 적재본
  - [`src/retrieval/graph_expansion.py`](../../src/retrieval/graph_expansion.py): 위반 유형 → 법령 조항 짝 조항 확장
- 근거 문서
  - [`docs/검색/GraphRAG_검색_전환_및_근거경로_2026-12-11.md`](../검색/GraphRAG_검색_전환_및_근거경로_2026-12-11.md)
  - [`docs/experiments/neo4j_fused_광고78건_재측정_2026-12-20.md`](../experiments/neo4j_fused_광고78건_재측정_2026-12-20.md): 광고 78건에서 기존 검색과 결과 78/78 동일, 팀 Aura 적재·연결 확인 후 운영 기본값 전환

#### 실제 실행 검증 (2026-12-22, 2026-12-23 운영 색인으로 재측정)

신규 골든셋 51건의 Hit@5는 3회 평균 0.784(40.0/51, 옵션 끔)로, 기존 78건의 0.940(73.3/78, 옵션 켬)보다 낮았다. 신규 51건도 옵션을 켜면 0.824(42.0/51)까지 오르지만, 같은 조건의 기존 78건보다는 낮다. 아래 표는 2026-12-23에 1회 측정한 값이고, 반복 결과는 "3회 반복 측정"에 있다.

**실험 조건**

| 항목 | 값 |
|---|---|
| 색인 | `dense-kure-v1-8b418a58-e967a98b9b17-ctx-v2-annex-heading-noparent-body-72a31c9ddb27-cfg-903c9969b549` (body-v1, 12-23 운영 반영) |
| 색인 일치 확인 | 청크 파일(`text_chunks.jsonl`)·문서 상태 파일(`document_status.csv`) 해시가 색인 manifest와 일치. 색인 청크 25,533개 |
| 검색기 | `neo4j_fused` (BM25 + Neo4j `VectorCypherRetriever`), 벡터 저장소 pgvector |
| 검색 전략 | `guarded_v17_llm`, 제품 정보 사용(`--use-product-facts`) |
| 기준일 | 2026-12-22 |
| 코드 | ad78 `df6893f`, new51 `bc34ff8` (둘 다 topK 수정 PR #285 포함, 커밋 전 변경 없음 `git_dirty: false`) |
| 대체 검색 | 두 세트 모두 `dense-fallback` 0건 (전부 Neo4j 경로로 검색) |

**평가셋**

| 평가셋 | 건수 | 출처 | 규칙 개발에 사용했는지 |
|---|---:|---|---|
| 기존 [`search_eval_ad_78_v4.jsonl`](../../data/data_evaluation/search_eval_ad_78_v4.jsonl) | 78 | 광고문구_검색골든셋_v1의 위반 문구 | 검색 규칙 개선에 사용 |
| 신규 [`search_eval_new_51.jsonl`](../../data/data_evaluation/search_eval_new_51.jsonl) | 51 | 광고문구_검색골든셋_v2(60건, 검수 완료)의 위반 문구. 적합 9건은 필수 근거가 없어 제외 | 2026-12-23 측정까지는 사용하지 않음. 2026-12-24 규칙 보완 때 일부 문항을 참고함. 기존 78건과 문구 중복 0건 |

**결과 (strict 기준)**

| 지표 | 신규 51건 | 기존 78건 | 차이 |
|---|---:|---:|---:|
| Hit@1 | 0.373 (19/51) | 0.628 (49/78) | −25.5%p |
| Hit@3 | 0.765 | 0.910 | −14.5%p |
| Hit@5 | 0.843 (43/51) | 0.949 (74/78) | −10.6%p |
| Hit@10 | 0.922 | 0.974 | −5.2%p |
| Recall@5 | 0.431 | 0.474 | −4.3%p |
| MRR | 0.592 | 0.774 | −18.2%p |
| 필수 근거 전부 확보 | 0.843 | 0.949 | −10.6%p |
| 응답 시간 평균 / p95 | 4.6초 / 5.6초 | 4.5초 / 6.0초 | — |

**새 청크·색인 적용 전후 (기존 78건)**

| 조건 | Hit@5 | MRR |
|---|---:|---:|
| 2026-12-21: 이전 색인(`…5fc2d1c4234b…a771849e25c4…`) + `fused` | 0.949 (74/78) | 0.774 |
| 2026-12-22: 새 색인(`…34d7a18eeaa1…2fabec2a9b96…`) + `neo4j_fused` | 0.936 (73/78) | 0.757 |
| 2026-12-23: 운영 색인(`…e967a98b9b17…72a31c9ddb27…`) + `neo4j_fused` + topK 수정 | 0.949 (74/78) | 0.774 |

- 이 비교에서는 색인과 검색기가 함께 바뀌었다. 2026-12-20 측정에서 `fused`와 `neo4j_fused`의 결과가 78/78 같았으므로, 점수 차이는 주로 청크·색인을 바꾼 데서 온 것으로 본다.
- 응답 시간은 실행 환경이 달라(12-21 다른 PC, 12-22 로컬에서 Neo4j Aura 원격 호출) 비교하지 않는다.

**해석과 한계**

- 검색 규칙을 기존 78건을 보며 개선했기 때문에 신규 데이터에서 성능이 낮게 나온 것으로 본다. 기존 평가셋 점수만 보면 처음 보는 문구의 성능을 과대평가할 수 있다.
- (12-22 색인 기준) 신규에서 Hit@5를 놓친 11건 중 4건이 5-나(시행령 별표1 제5호 나목, 원재료의 효능을 제품의 효능으로 오인하게 하는 표현. 예: "레몬의 상쾌함으로 몸속 노폐물을 씻어내는")였다(5-나 전체 6건). 나머지 7건은 코드별 1건씩이다.
- 신규 골든셋은 51건이라 코드별 표본이 3~9건뿐이다. 코드별 수치는 참고로만 본다.
- 같은 신규 골든셋(적합 9건 포함 60건)의 판정 정확도는 2.4 "독립 평가셋 판정 정확도"에 적었다.
- 운영 색인(body-v1)에서 신규 51건은 Hit@5가 40 → 43건으로 올랐고 Hit@1은 24 → 19건으로 내려갔다. 상위 5개 안에서는 정답을 더 찾지만 1위로 올리는 비율은 낮아졌다.
- AG-V2-0045는 Hit@5가 1에서 0으로 떨어졌다. LLM이 5-다를 고르는지에 따라 결과가 달라지는 문항이라, 3회 반복에서도 1회만 5위 안에 들었다.
- topK 수정 전후 두 세트의 Hit 숫자는 같았다(new51 MRR만 0.5925 → 0.5917).

#### 3회 반복 측정 (2026-12-24)

신규 51건의 Hit@5는 규칙 보완 옵션을 끈 상태에서 3회 평균 0.784(40.0/51, 범위 39~41건)였다. 2026-12-23에 1회 측정한 0.843(43/51)은 이번 3회 범위보다 높으므로, 신규 문구의 대표 수치로는 3회 평균을 쓴다.

| 세트 | 옵션 | Hit@1 평균 | Hit@3 평균 | Hit@5 평균 (범위) | Hit@10 평균 | MRR 평균 | Hit@5 표준편차 |
|---|---|---:|---:|---:|---:|---:|---:|
| 신규 51건 | 끔 | 0.392 | 0.706 | 0.784 (39~41건) | 0.856 | 0.568 | 0.020 |
| 신규 51건 | 켬 | 0.392 | 0.745 | 0.824 (41~43건) | 0.876 | 0.581 | 0.020 |
| 기존 78건 | 켬 | 0.637 | 0.902 | 0.940 (73~74건) | 0.974 | 0.772 | 0.007 |

- 조건: 코드 `158a1c6`, `git_dirty: false`, 전략 `guarded_v17_llm`, 검색기 `neo4j_fused`, strict 기준. 색인과 기준일은 위 실험 조건과 같다. 검색용 LLM 호출 실패와 dense 대체는 0건이다.
- 끔은 신규 문항을 참고하기 전의 규칙이므로 처음 보는 문구의 성능을 보여 준다. 켬은 현재 운영 설정의 참고값이고, 독립 평가 결과로 보지 않는다.
- 옵션은 `SEARCH_RULE_MISREAD_FIX`와 `SEARCH_INGREDIENT_FUNCTIONAL`이며 함께 켜고 껐다. 현재 운영 기본값은 둘 다 켬이다.
- 회차마다 LLM 답을 새로 받았다. 신규 51건의 켬은 같은 회차의 끔이 받은 답을 다시 써서 옵션의 차이만 비교했다.
- 회차 사이에 근거가 달라진 문항은 모두 LLM이 고른 조항이나 그 순서도 달랐다. LLM에 물은 문항 가운데 신규는 33건 중 14건, 기존은 49건 중 10건에서 고른 조항이 달라졌다. 기존 3건은 순서만 달랐다.
- 옵션을 켜면 3회 모두 Hit@5가 2건 늘었다. 늘어난 `AG-V2-0001`과 `AG-V2-0008`은 규칙을 만들 때 참고한 문항이라, 새 문구에서도 효과가 있다고 보지 않는다.
- LLM 답을 새로 받은 회차의 평균 응답 시간은 신규 5.7~6.6초, 기존 5.3~5.6초였다.
- 기존 78건은 켬만 쟀으므로, 반복할 때 점수가 얼마나 흔들리는지는 알 수 있지만 옵션의 효과는 알 수 없다.
- 결과: [`data/data_evaluation/search_baseline/repeat_20261224/`](../../data/data_evaluation/search_baseline/repeat_20261224/) (회차별 `run_info.json`, `scores.json`, `case_scores.jsonl`, `llm_answers.jsonl`)

**고친 정답(v3) 기준 재채점 (2026-12-29)**

측정 뒤 신규 51건 중 7건의 정답을 고쳤다. 저장된 검색 결과를 고친 정답으로 다시 채점하면 Hit@5 평균은 끔 0.863(44.0/51), 켬 0.902(46.0/51)다. 검색은 다시 하지 않았다.

| 옵션 | 정답 | Hit@1 평균 | Hit@3 평균 | Hit@5 평균 (범위) | Hit@10 평균 |
|---|---|---:|---:|---:|---:|
| 끔 | 측정 당시 | 0.392 | 0.706 | 0.784 (39~41건) | 0.856 |
| 끔 | 고친 정답(v3) | 0.464 | 0.784 | 0.863 (43~45건) | 0.915 |
| 켬 | 측정 당시 | 0.392 | 0.745 | 0.824 (41~43건) | 0.876 |
| 켬 | 고친 정답(v3) | 0.464 | 0.824 | 0.902 (45~47건) | 0.935 |

- 바뀐 대표 코드: `AG-V2-0005`·`0014`·`0026`은 2-라 → 2-다, `AG-V2-0007`은 4-나 → 5-아, `AG-V2-0039`·`0041`·`0042`는 5-나 → 3(추가 코드 5-나). 필수 근거도 함께 바뀌었다.
- 바뀐 7건은 모두 검수자가 다시 확인했다(앞의 4건 12-24~25, 뒤의 3건 12-29).
- 측정 결과가 나온 뒤에 정답을 고쳤으므로 점수가 오른 것을 검색 성능이 좋아진 것으로 보지 않는다. 두 기준의 점수를 함께 적는다.
- 고친 정답: [`search_eval_new_51_v3.jsonl`](../../data/data_evaluation/search_eval_new_51_v3.jsonl). `case_scores.jsonl`의 `afterTop10`과 v3의 필수 근거를 비교해 계산했다. 같은 방법으로 측정 당시 정답을 채점하면 기록된 Hit@1·5·10과 6회 모두 같다.

**3회 반복 재현 (LLM 답 저장 파일을 회차마다 새로 지정해야 답을 새로 받는다)**

```bash
IDX=dense-kure-v1-8b418a58-e967a98b9b17-ctx-v2-annex-heading-noparent-body-72a31c9ddb27-cfg-903c9969b549
OPT=off   # 켬은 on. 켬에서 끔과 같은 LLM 답을 쓰려면 같은 회차 끔의 llm_answers.jsonl을 먼저 복사한다
for i in 1 2 3; do
  OUT=tmp/repeat_search/new51_${OPT}_r$i; mkdir -p $OUT
  SEARCH_LLM_CACHE=$OUT/llm_answers.jsonl SEARCH_RULE_MISREAD_FIX=$OPT SEARCH_INGREDIENT_FUNCTIONAL=$OPT \
  uv run python -m scripts.score_search_eval_100 --eval-path data/data_evaluation/search_eval_new_51.jsonl \
    --vector-backend pgvector --retriever neo4j_fused --index-version $IDX --as-of-date 2026-12-22 \
    --use-product-facts --out-dir $OUT
done
# 기존 78건: --eval-path data/data_evaluation/search_eval_ad_78_v4.jsonl, OPT=on
```

**2026-12-23 1회 측정 재현**

```bash
uv run python -m scripts.build_search_eval_ad --gold 광고문구_검색골든셋_v2.jsonl --prefix search_eval_new
IDX=dense-kure-v1-8b418a58-e967a98b9b17-ctx-v2-annex-heading-noparent-body-72a31c9ddb27-cfg-903c9969b549
uv run python -m scripts.score_search_eval_100 --eval-path data/data_evaluation/search_eval_new_51.jsonl \
  --vector-backend pgvector --retriever neo4j_fused --index-version $IDX --as-of-date 2026-12-22 \
  --use-product-facts --out-dir data/data_evaluation/search_baseline/eval_new51_bodyv1_topkfix_20261223
# 기존 78건: --eval-path data/data_evaluation/search_eval_ad_78_v4.jsonl, --out-dir …/eval_ad78_bodyv1_topkfix_20261223
```

- 결과: [`data/data_evaluation/search_baseline/eval_new51_bodyv1_topkfix_20261223/`](../../data/data_evaluation/search_baseline/eval_new51_bodyv1_topkfix_20261223/), [`data/data_evaluation/search_baseline/eval_ad78_bodyv1_topkfix_20261223/`](../../data/data_evaluation/search_baseline/eval_ad78_bodyv1_topkfix_20261223/) (`scores.json`, `case_scores.jsonl`, `search_results.jsonl`)
- 측정 뒤 골든셋 v2의 검수 메모와 7건의 정답을 고쳐서, [`search_eval_new_51.jsonl`](../../data/data_evaluation/search_eval_new_51.jsonl)에 기록된 원본 해시가 지금 골든셋 파일과 다르다. 이 파일에는 측정 당시 정답이 그대로 있다. 위 첫 명령(`build_search_eval_ad`)을 지금 골든셋으로 실행하면 고친 정답이 들어가므로, 당시 점수를 재현할 때는 이 명령을 건너뛰고 저장된 파일을 쓴다.

#### 검색 방식별 비교 (2026-12-29 후속 검증)

운영 검색에서 BM25와 그래프의 효과를 확인했고, 시험한 재순위화 모델은 검색 점수를 낮춰 채택하지 않는 것을 추천한다. 모두 검색 결과만 평가했고 최종 판정은 재지 않았다.

| 바꾼 것 | 지표 | 기존 78건 | 신규 51건 | 반복 |
|---|---|---:|---:|---|
| BM25를 뺌 | Hit@5 | 73 → 68 | 47 → 43 | 1회 |
| 벡터를 뺌 | Hit@5 | 73 → 72 | 47 → 47 | 1회 |
| 그래프를 더함 | 필수 근거 2개를 10위 안에서 모두 찾음 | 0 → 73.3 | 1 → 46 | 3회 평균 |
| 재순위화 모델을 더함 | Hit@5 | 73.3 → 66 | 46 → 38.7 | 3회 평균 |
| 3홉을 더함 | Hit@5 | 73.3 → 73.3 | 46 → 46 | 3회 평균 |

- 정답 기준: 신규 51건은 고친 정답(v3)이다. 그래프를 더한 뒤 필수 근거를 모두 찾은 문항은 고친 정답으로 평균 46건, 측정 당시 정답으로 평균 42건이다.
- 반복: 3회 결과는 2026-12-24에 저장한 LLM 답 3벌을 썼다. 1회 결과는 그중 첫 번째 답만 써서 3회 평균과 값이 조금 다르다.
- 평가셋: 두 세트 모두 규칙을 고칠 때 전부 또는 일부를 참고해 완전히 독립된 평가셋이 아니다.
- BM25와 벡터: BM25를 뺐을 때의 감소는 두 세트 모두 95% 구간에서 확인됐다. 벡터를 뺐을 때의 차이는 확실하지 않다.
- 그래프: 별표 1의 세부 행과 짝을 이루는 법 제8조제1항의 호를 채운 효과다. Hit@5는 그래프를 더하기 전과 같다.
- 재순위화: 시험한 모델은 `BAAI/bge-reranker-v2-m3` 하나다. 다른 모델의 결과는 알 수 없다. 문항당 평균 약 3.1~3.2초가 늘었다(노트북 CPU, LLM 호출 시간 제외).

규칙에 걸리지 않는 새 표현 45건에서는 LLM을 쓰지 못할 때 벡터 검색의 효과가 확인됐다.

| 조건 (45건 중 Hit@5) | 하이브리드 | 벡터만 | BM25만 |
|---|---:|---:|---:|
| LLM 사용, 3회 평균 | 39.3 | 40.7 | 39.3 |
| LLM 없음, 1회 | 11 | 14 | 4 |

- 회차마다 검색용 LLM 답을 새로 받았다. LLM을 쓴 조건에서는 세 방식의 차이가 확실하지 않다.
- 광고는 AI가 쓴 가상의 문구다. 첫 점수를 본 뒤 한 명이 정답을 검수하고 문항을 뺐으므로 탐색적 결과로만 본다. 검수 전 57건의 하이브리드 평균은 50.3건이다.
- 근거: [검색 방식 비교](../experiments/검색방식_비교_2026-12-29.md), [새 표현 검색 시험](../experiments/새표현_검색시험_2026-12-29.md), [정답 검수표](../평가/새표현_광고_60건_정답검수_2026-12-29.md)

#### 장애 복구 실제 실행 검증 (2026-12-22)

실제 검색 서비스(`neo4j_fused`, pgvector 색인, 팀 Neo4j Aura)에서 Neo4j 장애를 일으켜 보니, 대체 검색으로 계속 응답하다가 장애가 풀리면 Neo4j 경로로 돌아왔다. 확인 항목 7개를 모두 통과했다.

- 팀 Neo4j는 끄거나 바꾸지 않았다. 장애는 검증 프로세스 안의 접속 주소와 검색 쿼리 문장만 바꿔서 만들었다.
- 조건: 12-22 색인(`…34d7a18eeaa1…2fabec2a9b96…`, 운영 반영 전), 검색 전략 `guarded_v17`(OpenAI 호출 없음), 그래프 짝 조항 확장 끔, 쉬는 시간 60초(운영 기본값). 질의는 신규 골든셋 3건(`AG-V2-0002`, `AG-V2-0003`, `AG-V2-0010`).

| 단계 | 일으킨 장애 | 기대 동작 | 결과 |
|---|---|---|---|
| S1 시작 장애 | 접속 주소를 없는 주소(`*.invalid`)로 두고 검색기 시작 | 검색기는 뜨고 pgvector로 대체 검색, 응답에 `dense-fallback` 표시 | 3건 모두 `FOUND`, 전부 대체 경로. 대체 결과가 같은 질의의 pgvector 검색 결과와 상위 10개까지 같음 |
| S2 연결 복구 | 주소를 되돌림 | 쉬는 시간이 지나면 다시 연결해 Neo4j 경로로 복귀 | 다시 연결 로그 확인, 3건 모두 `FOUND`·Neo4j 경로 |
| S3 검색 중 장애 | 연결된 상태에서 검색 쿼리를 문법 오류 문장으로 바꿈 | 그 요청은 대체 검색으로 응답 | Neo4j 서버가 `CypherSyntaxError`를 냄, 응답은 `FOUND`·대체 경로 |
| S3 쉬는 동안 | 장애 유지 | 쉬는 시간 동안 Neo4j를 부르지 않음 | Neo4j 호출 0회, 2건 모두 `FOUND`·대체 경로 |
| S3 복구 | 쿼리를 되돌림 | 쉬는 시간이 지나면 Neo4j 경로로 복귀 | 3건 모두 `FOUND`·Neo4j 경로 |
| S4 대체 끔 | `SEARCH_NEO4J_FALLBACK=off`에서 시작 장애 | 예전처럼 검색기 준비 실패 | `ServiceUnavailable` 예외로 준비 실패 |

- 대체할 때마다 경고 로그에 횟수와 이유가 남았다(예: `Neo4j 벡터 검색 대신 기존 dense 검색으로 찾습니다 (대체 15회째, 이유: CypherSyntaxError …)`).
- 검색 요청 하나가 내부에서 벡터 검색을 여러 번(3~4회) 부르므로 대체 횟수는 요청 수보다 많다.

**관찰과 한계**

- 시작할 때 Neo4j 주소에 접속할 수 없으면, 드라이버가 자체 재시도를 하느라 대체 검색으로 넘어가기까지 약 1분이 걸렸다. 서비스는 멈추지 않지만 워커 시작이 그만큼 늦어진다.
- 실제 네트워크 단절(방화벽 차단 등)은 재현하지 않았다. 접속 불가는 없는 주소로, 검색 중 오류는 서버가 거부하는 쿼리로 대신했다.
- 검증 중에는 그래프 짝 조항 확장을 끄고 벡터 검색 경로만 확인했다. 그래프 확장 장애는 확장만 생략하는 별도 경로다.

**재현**

```bash
uv run python -m scripts.verify_neo4j_fallback \
  --index-version dense-kure-v1-8b418a58-34d7a18eeaa1-ctx-v2-annex-heading-noparent-meta-2fabec2a9b96-cfg-903c9969b549 \
  --as-of-date 2026-12-22 --out data/data_evaluation/search_baseline/neo4j_fallback_20261222.json
```

- 결과: [`data/data_evaluation/search_baseline/neo4j_fallback_20261222.json`](../../data/data_evaluation/search_baseline/neo4j_fallback_20261222.json) (단계별 응답 상태·검색 경로·응답 시간, 확인 항목, 경고 로그). 약 3분 걸린다(쉬는 시간 60초를 두 번 기다린다).
- 대역을 쓴 단위 테스트([`tests/test_neo4j_cypher_retriever.py`](../../tests/test_neo4j_cypher_retriever.py)의 fallback 테스트 5개)로도 같은 동작을 확인한다.

### 2.2 검색 결과 재구성 및 다중 홉 추론 (충족, 한계 명시)

- 소스코드
  - [`src/retrieval/search_evidence.py`](../../src/retrieval/search_evidence.py): 규칙형 재순위, 3홉 인용 확장(`hop_items`), 공통 인용 필터
  - [`src/supervisor/review_retry.py`](../../src/supervisor/review_retry.py): 판정 전 재검색 루프(retry-v2)
  - [`src/retrieval/noise_filter.py`](../../src/retrieval/noise_filter.py): 제품 분류·광고 문구와 관계없는 법령 근거 제거
  - [`scripts/measure_review_retry.py`](../../scripts/measure_review_retry.py), [`scripts/compare_hop_filter_ad78.py`](../../scripts/compare_hop_filter_ad78.py): 측정·재현 스크립트
- 근거 문서
  - [`docs/experiments/광고문구_68건_재순위화비교_2026-12-16.md`](../experiments/광고문구_68건_재순위화비교_2026-12-16.md): 광고 68건 Hit@5 0.015 → 0.897
  - [`docs/experiments/재검색루프_판정포함_측정_2026-12-21.md`](../experiments/재검색루프_판정포함_측정_2026-12-21.md): CP12 dev78 78건, `guarded_v17_llm`, `neo4j_fused`, 판정 모델 `adguard-judge-v2`. 루프 78건 모두 실행, 16건에서 인용 조항 추가, 정답 68/78 → 69/78, 루프 추가 시간 평균 0.18초(p95 0.41초)
  - [`docs/experiments/재검색루프_공통인용_광고78_비교_2026-12-21.md`](../experiments/재검색루프_공통인용_광고78_비교_2026-12-21.md): 3홉 공통 인용 필터 비교와 재현 자료
  - [`docs/experiments/복합광고_다단계탐색_검증_2026-12-29.md`](../experiments/복합광고_다단계탐색_검증_2026-12-29.md): 위반 유형이 둘 이상인 광고 14건의 단일 검색·짝 조항·3홉 비교
- 한계: 그래프의 인용 관계 데이터가 적어 3홉으로 붙는 조항이 대부분 시행령 제2조(법 제8조 적용 대상 나열)이다. 판정 개선 효과는 확인하지 못했다. 인용 관계를 더 적재하면 다시 확인할 수 있다.

#### 실제 실행 검증 (2026-12-22)

같은 조건에서 루프 끔/켬을 3회씩 측정했는데, 루프를 켰을 때 판정·코드 정답이 3회 모두 1~2건 적었다(평균 68.3 → 67.0). 정답 근거 확보율은 같았다. 현재 인용 그래프에서는 재검색 루프가 판정 성능을 높인다는 증거가 없으므로 운영 기본값(꺼짐)을 유지한다.

**실험 조건**

| 항목 | 값 |
|---|---|
| 평가셋 | CP12 dev78 78건 (판정 모델 팀 측정 전용 세트, 2026-12-21 측정과 같은 파일). 입력 SHA-256 앞 16자리 `4ae2eacff7b2428a`, 정답 `270c83ba9b4fc46b` |
| 색인·검색기 | 12-22 색인(`…34d7a18eeaa1…2fabec2a9b96…`, 운영 반영 전), `neo4j_fused`, pgvector |
| 검색 전략 | `guarded_v17_llm` (2026-12-21 측정과 같음) |
| 판정 모델 | `adguard-judge-v2`, temperature 0, frequency_penalty 0.5 |
| 루프 | 상한 2회, 규칙 `retry-v2`, 3홉 인용 확장 |
| 코드 | `5236ced` (`fix/graphrag-report`) |
| 반복 | 3회. 회차마다 최초 검색을 새로 하고, 회차 안에서는 두 조건이 같은 최초 검색 결과를 쓴다 |

**결과 (78건 기준, 3회)**

| 지표 | 루프 끔 | 루프 켬 |
|---|---|---|
| 판정·코드 정답 (1/2/3회) | 69 / 68 / 68 (평균 68.3) | 67 / 67 / 67 (평균 67.0) |
| 판정(적합/부적합)만 정답 | 74 / 74 / 74 | 73 / 74 / 74 |
| 정답 근거 포함 (정답 조항이 있는 49건) | 48/49 (3회 같음) | 48/49 (3회 같음) |
| 평균 법령 근거 수 | 7.23 | 7.83 |
| 실행 성공 | 78/78 (3회) | 78/78 (3회) |
| "법무 검토 필요" 표시 | 5 / 4 / 4 | 3 / 4 / 3 |
| 판정 시간 평균 (p95) | 5.27초 (6.65~7.12초) | 4.97초 (6.77~6.93초) |
| 루프가 더한 시간 평균 (p95) | — | 0.14~0.23초 (0.23~0.40초) |

**일관성**

- 같은 조건 3회 반복에서 78건 중 77건의 판정·코드가 3회 모두 같았다(두 조건 모두). 흔들린 표본은 루프 끔의 `CP12D-D12-02`(정답 1회, 오답 2회), 루프 켬의 `CP12D-D30-02`(3회 모두 오답, 답만 달라짐)다.
- 최초 검색의 법령 근거 수는 3회 모두 표본별로 같았다.
- 이 측정은 검색용 LLM 답의 저장 파일을 회차마다 나누지 않았다. 저장된 답을 다시 쓴 회차가 있다면, 위 일관성에는 LLM 답이 달라질 때의 변동이 충분히 반영되지 않았을 수 있다.

**루프 동작**

- 3회 모두 78건에서 루프가 돌았고, 15건에 새 조항이 붙었다(합계 47개, 2회차 추가 0건, LLM 재검색 0회). 루프가 붙인 조항 중 정답 조항은 0건이었다.
- 회차마다 루프 끔과 켬의 판정이 다른 표본은 2건이었고, 모두 새 조항이 붙은 표본이었다.
- `CP12D-D12-01`(아연 함량과 기준 규격 기능 문구, 정답 적합)은 3회 모두 루프 끔에서 정답, 루프 켬에서 부적합(3) 오답이었다. 루프가 붙인 조항은 「식품 등의 표시ㆍ광고에 관한 법률 시행령」 제2조 1~3호(명칭, 소비기한, 유전자변형식품 표시 등 법 제8조 적용 대상 나열)였다. 판정 근거와 관계가 적은 조항이 판정을 바꾼 사례다.

**2026-12-21 측정과의 비교**

- 2026-12-21 1회 측정에서는 루프 켬이 1건 많았다(68 → 69, 개선 표본 `CP12D-D27-01`). 이번 3회 측정에서 `CP12D-D27-01`은 두 조건 모두 정답이어서, 1회 측정의 개선은 재현되지 않았다.
- 색인이 달라졌다(12-21 측정 당시 색인 → 새 색인). 루프가 붙인 조항의 종류(시행령 제2조)는 같다.

**결론과 한계**

- 현재 인용 관계 데이터로는 3홉 확장이 주로 시행령 제2조를 붙인다. 정답 조항을 새로 찾지 못했고 판정 정답은 1~2건 줄었다. `AGENT_REVIEW_RETRY`는 기본값인 꺼짐으로 둔다.
- 루프를 돌리는 데 드는 시간은 0.2초 안팎으로 짧다. 3홉에서 적용 대상 나열 조항을 거르는 필터([`docs/experiments/재검색루프_공통인용_광고78_비교_2026-12-21.md`](../experiments/재검색루프_공통인용_광고78_비교_2026-12-21.md))를 켠 조건이나, 인용 관계를 더 적재한 뒤 다시 측정할 수 있다.
- 운영 검색에 3홉을 더한 비교에서도 기존 78건과 신규 51건의 검색 점수가 바뀌지 않았다(2026-12-29, [검색 방식 비교](../experiments/검색방식_비교_2026-12-29.md)). 기존 26문항, 신규 17문항에 법령이 더 붙었지만 정답은 늘지 않았다.
- 인용 관계 보강은 효과가 작을 것으로 예상해 진행하지 않았다(2026-12-29 결정). 보강한 뒤의 효과는 측정하지 않았다.
  - 현재 그래프의 조항 간 인용(`REFERENCES`)은 45개다. 규칙([`src/graph_loading/provision_references.py`](../../src/graph_loading/provision_references.py))이 같은 법령 안의 "제N조 각 호"만 찾기 때문이다.
  - 항·호를 지정한 인용과 다른 법령 인용까지 찾도록 규칙을 넓히면 핵심 법령 4개(식품표시광고법, 같은 법 시행령·시행규칙, 기능성 표시·광고 규정)에서 약 338개가 나온다(청크 원문으로 계산한 어림값, 정확성은 검사하지 않음). 이 가운데 위반 유형을 정한 시행령 별표 1에서 나가는 인용은 9개다.
- dev78은 정답 조항이 지정된 49건 중 48건이 최초 검색에서 이미 정답 조항을 찾은 세트라, 루프를 돌려도 검색 정확도가 더 오르기 어렵다. 최초 검색이 정답을 놓친 사례에서의 효과는 측정하지 않았다.
- 루프 끔을 먼저 실행했기 때문에 판정 시간 차이에는 측정 순서의 영향이 섞였을 수 있다. 루프 효과로 보지 않는다.

**재현**

```bash
# dev78 파일(판정 모델 팀 제공)은 저장소 밖에 두고 tmp/experiments/llm_fallback/에 복사한다
export DENSE_VECTOR_BACKEND=pgvector
IDX=dense-kure-v1-8b418a58-34d7a18eeaa1-ctx-v2-annex-heading-noparent-meta-2fabec2a9b96-cfg-903c9969b549
for i in 1 2 3; do
  uv run python -m scripts.measure_review_retry --legal-strategy guarded_v17_llm --index-version $IDX \
    --output tmp/experiments/review_retry/dev78_20261222_rep$i
done
```

- 결과: [`docs/experiments/review_retry_dev78_20261222/`](../experiments/review_retry_dev78_20261222/)의 `rep1`, `rep2`, `rep3` (`manifest.json`, `rows.jsonl`, `summary.json`, `summary.md`). 회차당 약 19~21분.

#### 복합 광고의 다단계 법령 탐색 (2026-12-29)

위반 유형이 둘 이상인 광고 14건에서 그래프로 짝 조항을 붙이자 모든 위반의 근거를 갖춘 광고가 0건에서 평균 8건으로 늘었다. 이 효과는 이미 찾은 별표 1의 세부 행에 상위 법 조항을 채운 것이며, 놓친 위반 유형을 새로 찾은 것은 아니다. 3홉은 정답을 더하지 못했다. 판정은 짝 조항과 3홉 모두에서 좋아지지 않았다.

| 지표 (14건, 3회 평균) | 그래프 없음 | 짝 조항 추가 (운영 기본) | 3홉까지 추가 |
|---|---:|---:|---:|
| 모든 위반의 근거를 다 찾은 광고 | 0 | 8 (7~9) | 8 (7~9) |
| 모든 위반의 별표 1 세부 행을 찾은 광고 (법의 호는 빼고 셈) | 8 (7~9) | 8 (7~9) | 8 (7~9) |
| 찾은 법령 중 정답 비율 | 29.3% | 36.3% | 29.0% |
| 평균 검색 시간 (LLM 호출 시간 제외) | 2.87초 | 3.22초 | 3.38초 |
| 위반을 위반으로 판정 | 14 | 14 | 14 |
| 대표 위반 코드 일치 | 8.3 (8~9) | 8 | 7.7 (7~8) |
| 새로 붙은 조항을 인용한 답 | 해당 없음 | 0 | 0 |

- 조건: `guarded_v17_llm`, `neo4j_fused`, 판정 모델 `gemma4-judge-epoch2`. 검색은 저장된 LLM 답 3벌로 3회 쟀고, 판정은 1회차 검색 결과로 고정해 조건마다 3회 했다. "짝 조항 추가"에는 운영 기본인 인용 조항(최대 1개)도 들어 있다.
- 0건의 의미: 정답은 별표 1의 세부 행과 법 제8조제1항의 호를 모두 요구한다. 그래프가 없으면 법의 호를 찾지 못해 0건이 된다. 세부 행만 보면 그래프가 없어도 평균 8건이다.
- 3홉: 회차마다 평균 31개 조항을 더 붙였지만 정답은 0개였다. 모두 시행령 제2조제2~5호다.
- 판정: 그래프가 없어도 14건을 모두 위반으로 맞혀 더 오를 여지가 없었다. 모델은 별표 1의 행만 인용했다. 짝 조항은 상위 법 근거를 함께 보여 주는 용도이며, 판정을 높인다는 증거는 없다.
- 한계: 14건 중 9건이 같은 위반 조합(3 + 5-나)이다. 두 평가셋 모두 검색 규칙을 고칠 때 전부 또는 일부를 참고했고, 근거 정답은 점수를 본 뒤 확정했다(확정 전후 점수는 같음). 정상 광고가 없어 추가 조항이 정상 광고의 오판을 늘리는지는 알 수 없다. 모델이 위반 코드를 하나만 답하므로 모든 위반을 찾아냈는지도 알 수 없다.
- 근거: [복합 광고 다단계 탐색 검증](../experiments/복합광고_다단계탐색_검증_2026-12-29.md), [정답](../../data/data_evaluation/compound_evidence_gold_v1.jsonl), [검색 채점과 판정 결과](../../data/data_evaluation/search_baseline/compound_evidence_20261229/)

### 2.3 추론 흐름 및 모델 문맥을 위한 메모리 관리 연동 (충족)

- 소스코드
  - [`src/supervisor/checkpoints.py`](../../src/supervisor/checkpoints.py): LangGraph Postgres 체크포인터, 심의 완료 후 7일 보관
  - [`src/supervisor/review_graph.py`](../../src/supervisor/review_graph.py): 재시도 때 이전 검색 결과 이어 쓰기(`reusable_search`)
  - [`src/supervisor/suggestion.py`](../../src/supervisor/suggestion.py): 추천 문구 작업 문맥(원래 광고 문구, 최신 심의 보고서, 법무 의견, 같은 검토 건의 이전 추천 문구)
- 근거 문서
  - [`docs/agent/메모리_관리_구조_2026-12-20.md`](메모리_관리_구조_2026-12-20.md): 세 층 구조(진행 상태·작업 문맥·지식)와 재시도 이어 쓰기 확인 기록(`run_163` → `run_164`, 진행 기록 127건 이어 씀)

#### 실제 실행 검증 (2026-12-22)

실제 PostgreSQL 체크포인터로 재시도 이어 쓰기, 검토 건 사이 문맥 분리, 저장·복구 무결성(누락·중복·오염)을 확인했고 테스트 9개가 모두 통과했다. 이 과정에서 체크포인트 표가 없을 때 여러 연결이 동시에 처음 열면 교착이 난다는 것을 발견해 2026-12-24에 고쳤다.

**실행 조건**

| 항목 | 값 |
|---|---|
| DB | 공유 DB 서버의 테스트 전용 데이터베이스 `adguard_agent_test` (서비스 DB `adguard`와 분리). 테스트마다 작업표를 비우고 체크포인트 스키마를 새로 만든다 |
| 체크포인터 | LangGraph `PostgresSaver`, 전용 스키마 `agent_checkpoint` |
| 대상 | [`tests/test_agent_checkpoints.py`](../../tests/test_agent_checkpoints.py)(기존 6개), [`tests/test_agent_memory_integrity.py`](../../tests/test_agent_memory_integrity.py)(추가 3개) |
| 결과 | 9 passed (195초, SSH 터널 경유) |
| 검색·판정 | 테스트 대역. 저장·복구는 실제 DB에서 수행 |

| 검증 항목 | 확인한 내용 | 테스트 |
|---|---|---|
| 재시도 이어 쓰기 | 다른 DB 연결(다른 워커)에서 재시도해도 이전 검색 결과를 이어 쓰고 검색을 다시 하지 않음 | `test_retry_reuses_saved_search_across_connections` |
| 재시도 이어 쓰기 | 판정 모델 실패 뒤 격리 큐·워커 경로로 재시도해 성공 | `test_isolated_agent_worker_reuses_search_after_model_failure` |
| 실패한 검색은 이어 쓰지 않음 | 검색 실패 실행에서 재시도하면 처음부터 다시 검색 | `test_failed_search_is_not_reused` |
| 문맥 분리 | 검토 건 3개를 동시에 처리해도 각 실행의 저장 상태에는 자기 광고 문구·요청 번호·검색 결과·진행 기록만 있고, 다른 건의 문구는 한 글자도 없음 | `test_concurrent_reviews_keep_their_own_state` |
| 문맥 분리 | 재시도는 지정한 이전 실행의 저장 상태만 읽음 | `test_retry_reads_only_the_named_previous_run` |
| 무결성(누락) | 이어 쓴 검색 결과의 해시가 원본과 같고, 진행 기록 2건이 그대로 있음 | `test_reused_search_and_events_match_original_without_loss_or_duplication` |
| 무결성(중복) | 재시도의 재시도까지 진행 기록이 2건으로 유지되고, 화면에도 한 번씩만 다시 보냄 | 같은 테스트 |
| 무결성(오염) | 재시도 뒤 원래 실행의 저장 상태 해시가 바뀌지 않음 | 같은 테스트 |
| 보관 기간 | 7일 지난 실행만 지우고 최근 실행은 남김 | `test_cleanup_deletes_only_expired_runs` |
| 저장 위치 | 전용 스키마에만 표를 만들고 기존 public 표와 섞이지 않음 | `test_checkpointer_creates_its_own_schema_and_saves_under_run_id` |

**발견한 점과 한계**

- 체크포인트 표가 아직 없는 DB에서 여러 연결이 동시에 `open_checkpointer`를 처음 호출하면 PostgreSQL이 교착(`DeadlockDetected`)을 감지해 한쪽을 끊었다. 표를 만드는 연결은 인덱스를 만들다가 다른 연결이 끝나기를 기다리고, 다른 연결은 설정 잠금이 풀리기를 기다리기 때문으로 보인다([`src/supervisor/checkpoints.py`](../../src/supervisor/checkpoints.py)의 설정 잠금 구간). 표가 이미 있으면 생기지 않으며, 운영 DB에는 표가 있다. 체크포인터를 열지 못해도 심의는 진행되므로, 그 실행의 재시도 이어 쓰기에만 영향이 있다. 문맥 분리 테스트는 운영과 같게 표를 먼저 만든 뒤 동시에 실행했다.
- 2026-12-24 수정: 설정 잠금을 한 문장으로 기다리지 않고 `pg_try_advisory_lock`으로 0.1초마다 다시 확인하게 바꿨다. 임시 PostgreSQL 17에서 연결 4개를 동시에 처음 열었을 때 수정 전에는 3회 모두 교착이 났고, 수정 후에는 10회 모두 정상으로 열렸다. 같은 상황을 `test_first_open_is_safe_when_many_connections_start_together`로 CI에서 확인한다.
- 재시도할 때 이전 실행이 같은 검토 건인지는 확인하지 않는다. 이전 실행 번호는 백엔드가 같은 검토 건의 직전 실행으로 넘겨 준다.
- 추천 문구 작업 문맥(백엔드 DB의 검토 건별 이전 추천 문구)의 분리는 이 검증에 포함하지 않았다.

**재현**

```bash
# 터널로 공유 DB에 연결된 상태. AGENT_TEST_DATABASE_URL이 없으면 .env의 DATABASE_URL 서버에 adguard_agent_test를 만든다
uv run pytest tests/test_agent_checkpoints.py tests/test_agent_memory_integrity.py -q
```

### 2.4 LangGraph 기반 슈퍼바이저·계획·자기성찰 에이전트 (충족)

- 소스코드
  - [`src/supervisor/review_graph.py`](../../src/supervisor/review_graph.py): 심의 그래프
  - [`src/supervisor/review_plan.py`](../../src/supervisor/review_plan.py): 계획 단계(검색 전략·추가 근거 확인 여부 결정)
  - [`src/supervisor/review_checks.py`](../../src/supervisor/review_checks.py): 판정 후 규칙 점검(자기성찰)
  - [`src/supervisor/review_worker.py`](../../src/supervisor/review_worker.py): 운영 큐 워커(그래프 실행 진입점)
- 역할별 구현

| 역할 | 하는 일 | 구현 위치 | 방식 |
|---|---|---|---|
| 슈퍼바이저 | 작업을 받아 심의를 시작하고, 각 단계의 결과를 보고 다음 단계나 종료를 정함 | [`review_worker.py`](../../src/supervisor/review_worker.py)(`run_one`), [`review_graph.py`](../../src/supervisor/review_graph.py)(조건부 간선) | 고정 규칙 |
| 계획 | 검색 전략과 추가 근거 확인 여부를 정함 | [`review_plan.py`](../../src/supervisor/review_plan.py), `plan` 노드 | 고정 규칙(`plan-v1`) |
| 검색 | 법령·사례 근거를 찾음 | `search`·`supplement`·`rescue` 노드 | 하이브리드 검색, LLM은 최대 1회 |
| 판정 | 근거를 보고 적합·부적합과 위반 코드를 정함 | `judge` 노드 | 파인튜닝 모델 1회 |
| 자기성찰 | 판정 전에 부족한 근거를 더 찾고(`retry`), 판정 후 근거와 맞는지 점검함(`check`) | [`review_retry.py`](../../src/supervisor/review_retry.py), [`review_checks.py`](../../src/supervisor/review_checks.py) | 고정 규칙. `retry`는 필요할 때 LLM 보조 검색 |

- 실행 설정: 코드 기본값은 모두 꺼짐이다. `AGENT_REVIEW_GRAPH=on`이면 심의 그래프, `AGENT_REVIEW_PLAN=on`이면 계획 단계, `AGENT_CHECKPOINT=on`이면 상태 저장, `AGENT_REVIEW_RETRY=on`이면 재검색 루프를 쓴다. 뒤의 세 설정은 그래프를 켜야 동작하고, 재검색 루프는 계획 단계도 켜야 한다. `check`는 그래프를 켜면 항상 돈다.
- 근거 문서
  - [`docs/agent/자기성찰_설계_이유_2026-12-20.md`](자기성찰_설계_이유_2026-12-20.md)
  - [`docs/experiments/재검색루프_판정포함_측정_2026-12-21.md`](../experiments/재검색루프_판정포함_측정_2026-12-21.md)

#### 실제 실행 검증 (2026-12-22)

심의 그래프의 입출력, 상태 전이·분기, 정상·비정상 종료, 예외 처리·복구를 테스트 85개로 확인했고 모두 통과했다. 이번에 지나간 노드 순서, 판정 모델 실패 종료, 점검 오류 처리를 확인하는 테스트 13개를 추가했다.

**실행 조건**

| 항목 | 값 |
|---|---|
| 코드 | `bb099e6` + [`tests/test_review_graph_paths.py`](../../tests/test_review_graph_paths.py) 추가 |
| 환경 | Python 3.12.14, LangGraph 1.2.24, 체크포인터 `InMemorySaver` |
| 대상 | [`tests/test_review_graph.py`](../../tests/test_review_graph.py), [`test_review_plan.py`](../../tests/test_review_plan.py), [`test_review_retry.py`](../../tests/test_review_retry.py), [`test_review_checks.py`](../../tests/test_review_checks.py), [`test_review_graph_paths.py`](../../tests/test_review_graph_paths.py) |
| 결과 | 85 passed (0.41초) |
| 검색·판정 | 검색기 응답과 판정 모델은 테스트 대역. 검색 응답은 실제 검색기 기록(`ADAPTER_RECORD`)을 쓴다 |

상태 전이·분기 (지나간 노드 순서를 `graph.stream(stream_mode="updates")`로 기록)

| 조건 | 지나간 노드 |
|---|---|
| 기본 | search → to_evidence → judge → check |
| 계획 단계 사용 | plan → search → to_evidence → judge → check |
| 보완 검색 사용 | search → supplement → to_evidence → judge → check |
| 규칙 전략으로 법령 0건 (안전장치) | plan → search → rescue → to_evidence → judge → check |
| 재검색 루프 (1회차에 인용 조항 추가, 2회차에 추가 없음) | plan → search → retry → retry → to_evidence → judge → check |
| 재시도 (이전 실행의 검색 결과 이어 쓰기) | to_evidence → judge → check (계획·검색 생략) |

**종료 조건과 예외 처리**

| 구분 | 조건 | 결과 | 확인한 테스트 |
|---|---|---|---|
| 정상 종료 | 근거 확보 후 판정 | `SUCCEEDED`, 기존 함수(`evaluate_with_search`)와 완료 통지 동일 | `test_graph_gives_same_completion_as_existing_flow` 외 |
| 비정상 종료 | 검색기 예외·형식 오류 | search에서 끝남, `SEARCH_FAILED`, 판정 모델 호출 안 함 | `test_search_error_ends_right_after_search` 외 |
| 비정상 종료 | 근거 없음 | `NO_EVIDENCE` | `test_graph_failure_codes_match_existing_flow` |
| 비정상 종료 | 첨부 파일 포함 | 검색 전에 끝남, `INVALID_INPUT` | `test_attachment_ends_before_calling_search` |
| 비정상 종료 | 시간 제한 초과 | 완료 통지 없이 멈춤(`timed_out`) | `test_deadline_stops_without_completion` |
| 예외·복구 | 판정 모델 연결 실패·설정 누락 | `MODEL_FAILED`, 검색 결과는 체크포인트에 남음 | `test_judge_failure_ends_with_error_code_and_keeps_search_for_retry` |
| 예외·복구 | 판정 모델 출력 오류 | `INVALID_MODEL_OUTPUT`, 검색 결과는 체크포인트에 남음 | 같은 테스트 |
| 예외·복구 | 보완 검색 실패 | `SEARCH_FAILED` | `test_supplement_error_becomes_search_failed` |
| 예외·복구 | 안전장치·재검색 루프의 다시 찾기 실패, 3홉 확장 실패 | 지금까지의 결과로 판정 계속 | `test_retry_search_failure_continues_with_prior_payload`, `test_hop_failure_continues_with_prior_payload` |
| 예외·복구 | 판정 점검 오류 | 점검만 건너뛰고 판정 결과 유지 | `test_check_error_keeps_judged_completion` |
| 예외·복구 | 시간 초과 뒤 재시도 | 남은 검색 결과를 이어 써서 검색 생략 | `test_deadline_during_search_keeps_payload_and_retry_reuses_it` |
| 예외·복구 | 계획 단계 오류·지연 | 기본 계획으로 대체 | `test_planner_error_or_delay_falls_back_to_default_plan` |

**입출력 정합성**

- State에는 JSON으로 저장할 수 있는 값만 둔다(`test_checkpointer_saves_state_under_run_id`). 검색 응답은 §11 계약 모델(`SearchResult`)로, 판정 입력은 `FixedSearchResult`로 검증한다.
- 그래프의 완료 통지는 기존 단일 함수와 같다. 성공 1건, 실패 3종을 비교했다(`test_graph_gives_same_completion_as_existing_flow`, `test_graph_failure_codes_match_existing_flow`).

운영 환경 실행 기록 (2026-12-21, [`docs/agent/메모리_관리_구조_2026-12-20.md`](메모리_관리_구조_2026-12-20.md) 7절)

- 운영 큐 워커가 테스트 심의 `revw_084`/`run_165`를 처리했다. `VectorCypherRetriever search`, 판정 모델 HTTP 200, 백엔드 완료 통지 HTTP 200, 백엔드·Agent 큐 모두 `SUCCEEDED`.
- 판정 실패를 주입한 `run_163`을 `run_164`로 재시도해 성공했고, 검색 결과와 진행 기록 127건을 이어 썼다.

**한계**

- 위 테스트는 검색기와 판정 모델을 대역으로 바꿔 흐름만 확인한다. 실제 검색기·판정 모델을 포함한 종단 실행 결과는 아래 "독립 평가셋 판정 정확도"에 적었다.
- 판정 단계는 연결 오류(`httpx`), 설정 누락, 출력 오류만 실패 코드로 바꾼다. 그 밖의 예외는 그래프 밖(워커)으로 전달되며, 워커 단계의 처리는 이 검증에 포함하지 않았다.

**재현**

```bash
uv run pytest tests/test_review_graph.py tests/test_review_plan.py tests/test_review_retry.py \
  tests/test_review_checks.py tests/test_review_graph_paths.py -q
```

#### 독립 평가셋 판정 정확도 (2026-12-23)

측정할 때까지 개발에 쓰지 않은 사람 검수 60건으로 심의 엔진 전체(검색 → 판정 → 점검)를 실제 판정 모델로 돌린 결과, 판정 정확도는 86.7%(52/60), 판정·코드 정확도는 55.0%(33/60)였다. 검색용 LLM 답이 같을 때 2회 반복에서 60건 모두 판정과 코드가 같았다. 적합 문구를 부적합으로 잡은 경우는 없었다.

**실험 조건**

| 항목 | 값 |
|---|---|
| 평가셋 | 광고문구_검색골든셋_v2 60건(위반 51, 적합 9, 사람 검수 `APPROVED`). 2.1 신규 51건에 적합 9건을 더했다. 이 측정 시점까지 개발에 사용하지 않음 |
| 색인·검색기 | 운영 색인 body-v1(`…e967a98b9b17…72a31c9ddb27…`), `neo4j_fused`, pgvector |
| 검색 전략 | `guarded_v17_llm` (운영 기본값) |
| 판정 모델 | `adguard-judge-v2`, temperature 0, frequency_penalty 0.5 |
| 재검색 루프 | 꺼짐 (운영 기본값) |
| 기준일 | 2026-12-22 (2.1 검색 측정과 같음) |
| 코드 | main `548ea54` + 평가셋 변환 스크립트([`scripts/build_judge_eval_v2.py`](../../scripts/build_judge_eval_v2.py)). 검색·판정 코드 변경 없음 |
| 반복 | 2회. 두 회차가 검색용 LLM 답의 저장 파일을 함께 썼다 |

**결과 (60건 기준, 2회)**

| 지표 | 1회 | 2회 |
|---|---:|---:|
| 판정·코드 정답 | 33/60 (55.0%) | 33/60 |
| 판정(적합/부적합)만 정답 | 52/60 (86.7%) | 52/60 |
| 적합 9건 중 부적합으로 잡음 | 0건 | 0건 |
| 위반 51건 중 적합으로 봄 | 8건 | 8건 |
| 판정은 맞고 위반 코드만 틀림 | 19건 | 19건 |
| 정답 조항이 검색 근거에 포함 (위반 51건) | 48/51 | 48/51 |
| 실행 성공 | 60/60 | 60/60 |
| "법무 검토 필요" 표시 | 6 | 5 |
| 판정 시간 평균 (p95) | 6.59초 (8.72초) | 6.23초 (7.75초) |

**고친 정답 기준 재채점 (2026-12-29)**

2.1에 적은 7건의 고친 정답으로 저장된 판정을 다시 채점하면 판정·코드 정답은 2회 모두 35/60(58.3%)이다. 적합·부적합 정답은 바뀌지 않아 판정 정확도는 52/60 그대로다.

- `AG-V2-0005`·`0014`·`0026`은 오답에서 정답으로, `AG-V2-0007`은 정답에서 오답으로 바뀌었다. `AG-V2-0039`·`0041`·`0042`는 두 기준 모두 오답이다(모델은 4-라로 판정).
- 판정 결과가 나온 뒤에 정답을 고쳤으므로 33/60과 함께 적고, 모델 성능이 좋아진 것으로 보지 않는다.
- 위 결과표와 아래의 제품 종류별 표, 오류 분석은 측정 당시 정답 기준이다.

**제품 종류별 (2회 같음)**

| 제품 종류 | 건수 | 판정만 정답 | 판정·코드 정답 |
|---|---:|---:|---:|
| 일반식품 | 41 | 37 | 22 |
| 어린이 기호식품 | 10 | 6 | 5 |
| 건강기능식품 | 9 | 9 | 6 |

**오류 분석**

- 위반 51건 중 48건은 검색 근거에 정답 조항이 들어 있었지만, 코드까지 맞힌 것은 24건이다. 오류는 검색보다 판정 모델이 위반 코드를 고르는 단계에서 주로 생겼다.
- 자주 헷갈린 코드: 5-나 → 4-라 3건, 2-라 → 2-다 3건, 1-나·1-다·5-나 → 3 3건.
- 위반을 적합으로 본 8건 중 4건이 5-다(전체 6건), 2건이 5-카(전체 3건)였다.
- 이 8건은 2회 모두 정답 조항이 검색 근거에 들어 있었다(2026-12-29에 저장된 `rows.jsonl`의 `goldLawInEvidence` 확인). 따라서 정답 조항을 찾지 못해 생긴 오류는 아니며, 함께 들어간 다른 근거나 순서가 판정에 영향을 줬는지는 확인하지 않았다.
  - 5-다: `AG-V2-0043`·`0044`·`0045`·`0047`, 5-카: `AG-V2-0011`·`0018`, 2-다: `AG-V2-0024`, 5-나: `AG-V2-0040`
- 2회 반복에서 60건 모두 판정과 코드가 같았다. 인용한 근거는 3건에서 달랐다.

**해석과 한계**

- 검색 측정(2.1)과 마찬가지로, 개발 중 쓰지 않은 세트에서는 성능이 dev78보다 낮다. dev78(판정·코드 68/78 안팎)과는 세트와 색인이 달라 바로 비교하지 않는다.
- 반복은 2회다(dev78은 3회). LLM에 물은 47건은 저장된 같은 답을 썼기 때문에, 이 반복은 판정 모델의 일관성만 보여 준다. LLM 답을 새로 받으면 검색 근거가 달라질 수 있고(2.1 "3회 반복 측정"), 그때의 판정 변화는 측정하지 않았다.
- 건강기능식품 9건은 골든셋에 인정번호가 없어 인정번호 없이 측정했다.
- 판정 측정 스크립트는 제품명·원료를 넘기지 않는다. 검색 측정(2.1)은 `--use-product-facts`로 제품 정보를 썼다.
- 이 결과는 2026-12-24 검색 규칙 보완(PR #300, #301) 전 코드(`548ea54`)로 측정했으므로 보완 뒤의 성능이 아니다.
- 규칙을 보완할 때 신규 51건 중 일부 문항(`AG-V2-0001`, `AG-V2-0008` 등)을 참고했다. 따라서 보완 뒤 같은 세트로 다시 측정한 결과는 독립 평가셋 결과로 보지 않는다.
- 위반 코드를 더 정확히 고르게 하는 일은 판정 모델 쪽 과제다.
- "법무 검토 필요" 표시 수는 2회가 달랐지만(6, 5), 판정과 코드는 같았다.

**재현**

```bash
uv run python -m scripts.build_judge_eval_v2
IDX=dense-kure-v1-8b418a58-e967a98b9b17-ctx-v2-annex-heading-noparent-body-72a31c9ddb27-cfg-903c9969b549
for i in 1 2; do
  uv run python -m scripts.measure_review_retry --input tmp/experiments/judge_v2_60/input.jsonl \
    --answers tmp/experiments/judge_v2_60/answer.jsonl --set-name "광고문구 검색골든셋 v2 60건 (사람 검수)" \
    --conditions loop_off --index-version $IDX --output tmp/experiments/judge_v2_60/rep$i
done
```

- 결과: [`docs/experiments/judge_v2_60_20261223/`](../experiments/judge_v2_60_20261223/)의 `rep1`, `rep2` (`manifest.json`, `rows.jsonl`, `summary.json`, `summary.md`)와 두 회차가 쓴 LLM 답 `llm_answers.jsonl`(47건). 회차당 약 10분.
- `build_judge_eval_v2`는 지금 골든셋을 읽으므로 고친 정답으로 채점한다. 측정 당시 정답은 코드 `548ea54`의 골든셋 파일에 있다.

최신 검색 코드와 판정 모델 gemma4-judge-epoch2로 같은 60건을 다시 판정한 결과, 판정 정확도는 57/60(95.0%), 정상 광고 오판은 0/9, 대표 위반 코드 일치는 35/51(68.6%), 판정·코드 모두 정답은 44/60(73.3%)이었다(2026-12-29, 고친 정답 기준, guarded_v17_llm, 1회차 값). 같은 정답 기준의 2026-12-23 결과는 판정 52/60, 판정·코드 35/60이다. 두 측정은 판정 모델, 검색 규칙, 기준일, 원료 전달 여부가 모두 달라 점수 차이를 한 가지 원인으로 설명할 수 없다. 위반 51건 중 일부는 2026-12-24 규칙 보완 때 참고했으므로 완전히 독립된 평가가 아니다. 가드레일과 LangGraph 전체 흐름을 거치지 않고 판정 단계만 측정했다. 자세한 내용은 [판정 재측정](../experiments/판정_재측정_2026-12-29.md)에 있다.

### 2.5 실시간 지식 그래프 시각화와 추론 과정 표시 (세부 수행내용)

심의하는 동안 검색·연결·판정 기록을 화면으로 보내므로, 사용자는 어떤 조항을 거쳐 판정이 나왔는지 지식 그래프 경로와 단계별 설명으로 볼 수 있다.

- 소스코드
  - [`src/retrieval/progress.py`](../../src/retrieval/progress.py), [`src/supervisor/progress_sink.py`](../../src/supervisor/progress_sink.py): 검색과 심의의 진행 기록을 만들어 백엔드로 전송
  - [`src/backend/app/agent/run_events.py`](../../src/backend/app/agent/run_events.py): 진행 기록 저장과 조회 API
  - [`src/frontend/src/components/domain/traceGraph.ts`](../../src/frontend/src/components/domain/traceGraph.ts): 기록을 법령 → 조·별표 → 호 → 목 → 위반 유형 경로로 변환. 기록에 없는 연결은 만들지 않음
  - [`src/frontend/src/components/domain/InferenceTrace.tsx`](../../src/frontend/src/components/domain/InferenceTrace.tsx): 그래프(`@xyflow/react`)와 추론 과정 표시. 마케팅 결과 화면과 법무 상세 화면에서 사용
- 근거 문서
  - [`docs/백엔드/실시간_경로추적_진행기록_계약.md`](../백엔드/실시간_경로추적_진행기록_계약.md)
  - [`docs/백엔드/실시간_추론경로_백엔드_검증.md`](../백엔드/실시간_추론경로_백엔드_검증.md)
- 한계: 쪽 단위 자료와 사례는 그래프에 그리지 않고 개수만 표시한다. 추론 과정 목록에서 확인할 수 있다.

## 3. 세부 수행내용 중 채택하지 않은 항목

### 3.1 Neo4j GDS 기반 지식 추천

서비스 사용자가 GDS 분석 결과를 쓸 상황이 없어 채택하지 않았다.

- 이 서비스는 광고 문구를 심의하고 안전한 대체 문구를 만들며, 사용자는 문장 하나를 두고 "어떤 조항에 걸리는지"와 "어떻게 고치면 되는지"를 묻는다.
- 이 질문에 필요한 그래프 추론(관련 조항, 짝 조항, 인용 조항 찾기)은 벡터 검색과 Cypher 관계 확장으로 구현했다(2.1, 2.2).
- GDS는 중심성, 유사 노드 군집처럼 그래프 전체를 분석할 때 유용하다. 활용안 세 가지를 검토했지만 채택하지 않았다.

| 검토한 활용안 | 채택하지 않은 이유 |
|---|---|
| 비슷한 행정처분 사례 추천(처분 사례–인용 조항 노드 유사도) | 추천 문구 챗봇 사용자가 처분 사례를 찾지 않아 호출되지 않는 기능이 됨 |
| 원료별 인정 기능성 문구 추천 | 원료 → 기능성 문구 관계를 직접 조회하면 되므로 GDS를 거칠 이유가 약함 |
| 3홉 공통 인용 조항을 중심성으로 판별 | 인용 관계 자체가 적어, 중심 조항을 걸러도 3홉이 붙일 조항이 남지 않음(2.2 한계) |

- 팀 Aura에서 `gds.version()`을 호출하면 Aura Graph Analytics 응답이 와서 그래프 분석 기능이 연결된 것으로 보인다(실제 알고리즘 실행은 확인하지 않음). 쓸 상황이 생기면 처분 사례 5,072건과 인용 관계(CITES 3,125건)로 시작할 수 있다.

### 3.2 Streamlit 대화형 인터페이스

서비스 화면은 React 프런트엔드([`src/frontend`](../../src/frontend/))로 구현해 Streamlit을 별도로 만들지 않았다.

- 심의 결과, 근거, 지식 그래프 경로, 추천 문구 대화는 React 화면에서 제공한다.
- 같은 기능의 Streamlit 화면을 따로 두면 화면과 백엔드 연동을 두 벌로 관리해야 해서 유지 비용만 늘어난다.

## 4. 작업 구분

- 검색기·GraphRAG·pgvector, 심의 그래프·체크포인터·계획·점검, 재검색 루프와 측정: [@als00als](https://github.com/als00als)
- 판정 모델(vLLM·파인튜닝)과 백엔드↔Agent 연동 계약: [@gipyohong](https://github.com/gipyohong)
- 프런트엔드 화면: [@Gahyun0121](https://github.com/Gahyun0121), [@seventy4-git](https://github.com/seventy4-git) 
- 백엔드·인증: [@Gahyun0121](https://github.com/Gahyun0121)
- 온톨로지·스키마 설계, 데이터 파싱·청킹: [@als00als](https://github.com/als00als), [@youkun119](https://github.com/youkun119-netizen)
