# 검색 평가셋 40건 잠정 검색 기준선 (2026-12-05)

상태: **잠정 검색 기준선 (PROVISIONAL)**. 검수 상태를 확인하기 전에는 공식 기준선으로 쓰지 않는다.

이 결과는 CoT·ReAct 실험의 A/B/C/D 공통 최초 검색 결과가 **아니다**. 판정 실험의 최초 검색은 통합 판정 평가셋이 확정된 후 [`capture_initial_search.py`](../../scripts/capture_initial_search.py)로 따로 만든다([검색 준비 문서](cot_react_search_prep_2026-12-05.md)).

## 검수 상태 불일치

| 출처 | 기록 |
| --- | --- |
| [`검색_평가셋_40건_v2.jsonl`](../../data/data_evaluation/검색_평가셋_40건_v2.jsonl) | 40건 모두 `status=APPROVED`, `review.review_status=APPROVED`, 독립 검수자 `youkun`, 2026-12-03T16:48:47+09:00 |
| [검수 보고서](../검색_평가셋_40건_검수보고서.md) 3행 | "독립 검수자 **승인 전** 단계이며, …" |
| 같은 보고서 20행 | "최종 잔여 요건은 독립 검수자 승인입니다." |

두 기록이 맞지 않는다. 파일의 `metadata.note`와 각 사례의 `review.review_note`는 `?` 문자로 저장되어 있어 원래 문구를 읽을 수 없다. 평가셋 담당이 최종 상태를 확인한 후에 "잠정"을 뗀다. 이 측정에서는 평가셋 파일을 고치지 않았다.

## 실행 조건

| 항목 | 값 |
| --- | --- |
| 명령 | `uv run python -m scripts.score_search_eval_40 --index-version <아래 색인> --as-of-date 2026-12-05 --out-dir data/data_evaluation/search_baseline/provisional_40_v2_20261205` |
| 검색 경로 | `src.retrieval.search_evidence.search_evidence`, `review_worker --search live`와 같은 초기화(`.env`를 읽고 `initialize_search(graph_expansion=True, legal_strategy="guarded_v8")`) |
| 검색 방식·전략 | fused(BM25+KURE) · `ad-copy-legal-v8.1-candidate-guard` · 별표 1 예시 문구 매칭 켬(임계값 0.6496) · 판정 행 예약 3칸 |
| 색인 | `dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549`(현재 운영 기본값과 같음, 명시 고정) |
| 그래프 | `neo4j-defined-by-pair-v1`, DB `9ce17d97`. 80개 요청 모두 `USED`(장애로 건너뛴 요청 0) |
| 요청 | `searchTargets=[LEGAL_PROVISION, REFERENCE_CASE]`, `topK={법령 5, 사례 3}`, `datePolicy=IN_FORCE`, `asOfDate=2026-12-05`, `productCategory=GENERAL_FOOD`(평가셋에 분류가 없음) |
| 재현성 | 80개 요청 모두 같은 요청을 두 번 보내 응답이 같았다 |
| 코드 | 커밋 `fcdf247`. `git_dirty=true`는 검색 경로 밖 그래프 적재 파일의 다른 작업자 미커밋 변경과 이번에 추가한 새 파일 때문이다. 검색기 파일(`src/retrieval/search_evidence.py` 등)은 수정하지 않았다 |

채점은 기존 [`run_retrieval_poc.judge()`](../../scripts/run_retrieval_poc.py)를 그대로 쓴다.

- strict: `relevant_chunk_ids`가 top-k에 있음
- lenient: strict 또는 `allowed_answer_chunk_ids`가 top-k에 있음, 또는 청크 본문(공백 제거)에 정답 인용문이 들어 있음
- 순위: 검색 응답 `results`의 순서. 법령 5건 → 그래프 짝 조항 → 참고 사례 3건 순이며, 판정 모델이 보는 순서와 같다
- Recall@k: 사례별 `required_evidence_units` 재현율의 평균. 현재 모든 사례가 1단위라 Hit@k와 값이 같다

입력은 두 가지로 쟀다.

- **query**: 평가셋의 질의문을 `claim.text`로 보낸다. 기존 평가 코드와 같은 기준이며, 서로 다른 입력이 40개다.
- **ad_copy**: 광고 원문을 보낸다. 운영 워커가 실제로 보내는 입력이지만, 서로 다른 문구가 5개뿐이라 그룹마다 8건이 같은 결과를 공유한다.

## 결과 (잠정)

| 입력 | 기준 | Hit@1 | Hit@3 | Hit@5 | Hit@10 |
| --- | --- | --- | --- | --- | --- |
| query | strict | 8/40 | 16/40 | 22/40 | 36/40 |
| query | lenient | 9/40 | 20/40 | 24/40 | 36/40 |
| ad_copy | strict | 8/40 | 8/40 | 8/40 | 40/40 |
| ad_copy | lenient | 8/40 | 24/40 | 32/40 | 40/40 |

구간별 결과(query, strict, Hit@5 / Hit@10)는 다음과 같다. 개발 24건은 22/24, 23/24이고, 검증 8건은 0/8, 6/8, 시험 8건은 0/8, 7/8이다.

그룹별로 보면 결과가 정답 유형에 따라 갈린다.

| 그룹(구간) | 정답 근거 | query strict Hit@5 | ad_copy strict 첫 정답 순위 |
| --- | --- | --- | --- |
| G01(개발) | 법 제8조 제1항 제3호 | 7/8 | 7위(그래프 짝 조항) |
| G02(개발) | 별표 1 제5호 나목(R025) | 7/8 | 1위 |
| G03(개발) | 별표 1 제3호(R012) | 8/8 | 8위(그래프 짝 조항) |
| G04(검증) | 해설서·사례집 쪽(참고 사례) | 0/8 | 7위(참고 사례) |
| G05(시험) | 처분 사례(참고 사례) | 0/8 | 6위(참고 사례) |

## 해석할 때 주의할 점

- **G04와 G05는 정답이 참고 사례다.** 운영 응답에서 참고 사례는 법령 5건과 그래프 짝 조항 뒤에 오므로 strict Hit@1~5가 구조적으로 0이 된다. 검증·시험 구간의 Hit@5=0은 검색 실패라기보다 응답 순서 때문이다. 대상별 순위로 다시 채점할지는 팀이 정한다.
- **Hit@10은 사실상 응답 전체를 뜻한다.** 운영 응답의 길이는 8~13건이다.
- **ad_copy 입력의 strict 첫 정답 중 16/40은 그래프 짝 조항이 붙인 것이다.** G01과 G03에서 정답 조항이 검색 상위 5건 밖에 있고, 그래프가 붙여 7~8위로 들어온다. query 입력에서는 1/40이다.
- 40건은 5개 문항 × 질의 8개 변형이다. 표본이 서로 독립적이지 않으므로 일반화된 성능으로 쓰지 않는다.
- 평가셋 정답 ID는 2026-12-03 청크(`1c53c80c`)로 만들었고, 색인은 `178dd5f712d2` 청크다. 정답 청크 ID는 현재 청크(23,865개)에 모두 존재함을 확인했다.

## 산출물

- [`scores.json`](../../data/data_evaluation/search_baseline/provisional_40_v2_20261205/scores.json): 상태 표기, 검수 불일치, 설정·버전, 출처(커밋·파일 해시), 전체·구간·그룹별 분자/분모
- [`search_results.jsonl`](../../data/data_evaluation/search_baseline/provisional_40_v2_20261205/search_results.jsonl): 80줄(입력 2종 × 40건). 줄마다 검색 요청·응답 원문(후보 ID·본문·순서·상태·색인 버전), 해시, 질의 확장·예약·그래프 추가 기록, 표본별 채점을 담는다
