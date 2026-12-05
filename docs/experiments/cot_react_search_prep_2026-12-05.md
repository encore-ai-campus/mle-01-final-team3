# CoT·ReAct 실험 검색 쪽 준비 (2026-12-05)

대상: Supervisor·모델 담당. 근거 계약: [실험 계약 초안](cot_react_experiment_contract.md).

이 문서는 A/B/C/D 공통 최초 검색과 보완 검색 경로를 다룬다. 검색 평가셋 40건의 [잠정 검색 기준선](search_eval_40_provisional_baseline_2026-12-05.md)과는 **다른 산출물**이다.

## 1. 현재 운영 검색 경로 (코드 확인, 커밋 `fcdf247`)

1. `review_worker.main()`은 `.env`를 읽은 후 `initialize_search(--index-version, graph_expansion=True, legal_strategy="guarded_v8")`를 호출하고, `run_one()`을 거쳐 `evaluate_with_search(job, search_evidence, judge)`로 들어간다.
2. `retrieval_request(job, 오늘 KST)`가 요청을 만든다.
   - 광고 문구 전체를 문장 `s1` 하나로 보낸다. `context`는 빈 문자열이다.
   - 대상은 `LEGAL_PROVISION`(topK 5)과 `REFERENCE_CASE`(topK 3)이다. 건강기능식품이고 인정번호가 있으면 `PRODUCT_FACT`(topK 5)가 추가된다.
   - `datePolicy=IN_FORCE`, `filters={}`, `indexVersion`은 요청에 없다.
3. `EvidenceSearchService.search_evidence()`의 동작
   - 색인 선택: `--index-version`이 없으면 `tmp/retrieval/dense`에서 smoke가 아닌 색인 중 `build.finished_at`이 가장 늦은 것을 고른다. 현재 `…178dd5f712d2…d3ba3904c924…`이 선택된다. 로컬 디렉터리에 따라 바뀌므로 실험에서는 명시해야 한다.
   - 법령 검색: fused(BM25+KURE) 원 질의 → 판정 행 집합에서 원 질의·v8 가설 질의·예시 문구를 RRF로 결합 → R012 조건 검사 → 적용 범위 우선 정렬 → 판정 행 3칸 예약 → 영양성분 예외 보존 순으로 처리한다.
   - 그래프: 법령 결과 **뒤에** 짝 조항을 붙인다. 순서는 바꾸지 않는다. Neo4j 장애는 짝 조항을 생략할 뿐 실패로 보고되지 않는다.
4. 응답 형식(§11, `SearchResult`)
   - `results` 순서: 대상 순서(법령 → 짝 조항 → 사례 → 제품 사실)와 대상 안의 순위
   - 후보마다 `chunkId`, `documentId`, `quote`(청크 원문 전체), `citation`, `source`, `temporalStatus`, `effectiveFrom/To`, `applicability`, `conditions`, `score`, `supportingSources`(짝 조항의 출발 조항)가 있다
   - 응답 전체에 `targetStatuses`(대상별 FOUND/NO_MATCH/FAILED, 건수), `indexVersion`, `asOfDate`, `datePolicy`, `failure`가 있다
   - 순위 번호는 응답에 없고 배열 순서로만 표현된다
5. `search_from_retrieval()`이 응답을 판정 입력으로 바꾼다. ID는 `law:{chunkId}` 형식이다. 이 단계에서 `allowedCodes`를 계산하고, CONFIRMED가 아닌 제품 사실은 버린다.

## 2. 최초 검색 결과 저장·재사용

새 모듈 [`src/retrieval/search_snapshot.py`](../../src/retrieval/search_snapshot.py)는 표준 라이브러리만 쓰므로 Supervisor가 검색 의존성 없이 import할 수 있다. 기존 검색기·Supervisor 코드는 수정하지 않는다.

- **저장**: `snapshot_record()`가 `search_evidence()` 응답의 `model_dump(mode="json")`을 그대로 담는다. 요청·응답 원문과 각 SHA-256이 함께 남으며, 후보를 추가하거나 순서를 바꾸지 않는다.
- **재생**: `ReplaySearch(read_jsonl("initial_search.jsonl"))`를 `evaluate_with_search(job, search, judge, as_of=표본 asOfDate)`의 `search`로 넘긴다.
  - 요청이 저장한 요청과 정확히 같을 때만 응답을 돌려준다. 다르면 `SnapshotMiss`가 난다.
  - Supervisor는 이 예외를 SEARCH_FAILED로 바꾸므로, 실행 후 **`replay.misses == []`를 확인**해야 한다.
  - `read_jsonl()`은 해시가 원문과 다르면 거부한다.
- **수집 명령**: [`scripts/capture_initial_search.py`](../../scripts/capture_initial_search.py)는 운영 워커와 같은 초기화로 `initial_search.jsonl`과 `manifest.json`을 만든다.
  - `manifest.json`에는 설정, 색인, 전략 버전, 예시 해시, 그래프 DB, 입력 해시, 커밋이 기록된다.
  - 표본마다 질의 확장, 예약 행, 그래프 추가 조항이 기록되고, 그래프 장애로 건너뛴 경우는 `UNAVAILABLE_SKIPPED`로 표시된다.
  - 기존 파일은 덮어쓰지 않는다.

## 3. 보완 검색 인터페이스 (Supervisor가 호출 여부·횟수 관리)

```python
from src.retrieval.search_snapshot import supplementary_search
retry_request, retry_response, merged = supplementary_search(
    search_evidence,                 # 같은 프로세스에서 초기화된 검색기
    initial_request, initial_response,  # 저장한 최초 요청·응답
    ["LEGAL_PROVISION"],             # 부족한 대상 (최초 요청에 있던 대상만)
    top_k=None,                      # 기본: 최초 topK × 2 (최초보다 작게는 불가)
    context=None)                    # 기본: 최초와 같음(빈 문자열)
evidence = search_from_retrieval(merged, job)   # 기존 경로 그대로
```

| 구분 | 내용 |
| --- | --- |
| 검색 쪽이 유지하는 것 | `runId`, `stage`, 원 광고 문구(`claim`), 제품 정보(분류, 주원료, 인정번호), `filters`, `asOfDate`, `datePolicy`, 최초 응답의 `indexVersion`(고정). 그사이 새 색인이 생겨도 같은 색인을 쓴다 |
| 검색 쪽이 바꾸는 것 | `requestId`에 `:retry1`을 붙인다. `searchTargets`는 부족한 대상만 남기고, `topK`는 늘린다 |
| 거부하는 경우 | 최초 요청에 없던 대상, 보완 요청을 다시 보완하는 경우(최대 1회), 최초 응답에 색인 버전이 없는 경우(최초 검색 FAILED) |
| 병합 규칙 | 최초 결과의 순서와 내용은 그대로 둔다. 보완 결과 중 최초에 없던 (대상, chunkId)만 보완 응답 순서대로 뒤에 붙인다. 보완 대상이 FAILED면 그 대상은 최초 상태를 유지한다 |
| Supervisor 입력 | 저장한 최초 요청·응답, 부족 대상 목록, 근거 부족 사유(기록용) |
| Supervisor 출력 | 보완 요청·응답 원문(`snapshot_record(..., record_type="retry_search")`로 `retry_search.jsonl`에 저장), 병합 응답, 호출 여부·횟수·사유·지연 시간 |

**주의**: 검색기는 결정적이다. 80개 요청을 재실행해 모두 같은 응답을 확인했다. 그래서 같은 요청을 다시 보내면 같은 결과가 나오므로, 보완 검색이 의미를 가지려면 깊이(topK)나 문맥 중 하나가 달라야 한다. 기본값은 깊이 2배다. 계약 초안의 사유별로 보면 효과가 다르다.

- 사유 1a, `LEGAL_PROVISION` NO_MATCH: 날짜·범위 필터로 후보가 0개인 경우라 깊이를 늘려도 그대로일 가능성이 높다.
- 사유 1b, 조항 위치가 있는 법령 후보 없음: 깊이 확장이 실제로 도움이 될 수 있다.
- 사유 2, `PRODUCT_FACT` NO_MATCH: 같은 인정번호를 다시 조회하면 결과가 같다. 계약대로 번호를 만들지 않는다면, 이 사유의 재검색은 실익이 없다.

## 4. 스모크 테스트 (스모크 테스트이며 공식 성능 점수가 아님)

입력은 [`tmp/cot_react_smoke/smoke_input.jsonl`](../../tmp/cot_react_smoke/smoke_input.jsonl)의 5건이다.

- 40건 v2의 개발 구간 광고 문구 3개(Q01·Q09·Q17)
- 시연용 벌꿀 문구 1개
- 제품 사실 경로 점검용 합성 문구 1개(인정번호 `2023-40`, 테스트 고정값)

정답 원장의 검증·시험 표본은 쓰지 않았다. 출력은 `tmp/`에 있으며 git에 올리지 않는다.

| 점검 | 결과 |
| --- | --- |
| 변경 전후 동작 동일성(그래프 끔: 기존 코드만으로 만든 응답 vs `capture_initial_search`) | 5/5 응답 SHA-256 동일, 같은 요청 재실행 5/5 동일 |
| 운영 설정(그래프 켬) 최초 검색 | 5/5 FOUND, 그래프 `USED` 5/5. 벌꿀 문구 짝 조항(제8조 제1항 제3호·제1호)이 12-04 기록과 같다 |
| 재생 4회(A/B/C/D 자리) | 20회 호출, 누락 0. 표본마다 판정 입력 해시 4회 동일 |
| 보완 검색(법령, topK 10) | 5/5에서 색인 고정, 입력·기준일 유지, 최초 결과 순서 보존. 추가 후보 4~6건, 0.6~1.8초 |
| 단위 테스트 [`tests/test_search_snapshot.py`](../../tests/test_search_snapshot.py) | 6 passed. 기존 검색·Supervisor 테스트 7개 파일은 91건 중 90건 통과 |

기존 테스트 실패 1건은 `test_evidence_contract.py::test_new_index_with_same_model_reuses_encoder_and_default_stays_pinned`이다. pytest 임시 경로가 Windows 경로 길이 한도를 넘어서 실패하며, 이번 변경과 무관하다.

## 5. 통합 판정 평가셋 확정 후 실행 절차

1. 평가셋 담당이 확정 파일 경로와 해시를 알린다. 각 줄에 `id`, `text`, `productCategory`, `recognitionNo`, `asOfDate`, `split`이 필요하다(`model_gold_v1.jsonl`과 같은 필드).
2. 색인 버전과 그래프 DB를 manifest에 고정하고 검증 구간을 수집한다.

   ```powershell
   uv run python -m scripts.capture_initial_search --input <확정_판정_평가셋.jsonl> --split validation `
     --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 `
     --repeat-check --out-dir data/data_evaluation/cot_react/<실험버전>/validation
   ```

3. `manifest.json`에서 다음을 확인한다. `graphExpansion`이 null이 아니어야 하고, 표본별 `trace.graph.status`에 `UNAVAILABLE_SKIPPED`가 없어야 하며, 모든 `repeatIdentical`이 true여야 한다. 하나라도 어긋나면 다시 수집한다.
4. 모델·Supervisor 담당은 `ReplaySearch`로 A/B/C/D를 실행하고, C/D에서는 `supplementary_search`를 최대 1회 쓴다. 실행 후 `misses`가 비어 있는지 확인한다.
5. 검증 구간에서 설정을 고정한 후 `--split test`로 시험 구간을 한 번 수집·실행한다.

## 6. 팀 합의가 필요한 항목

- [ ] 적용 조건·예외 부족을 재검색 사유로 쓸지, 쓴다면 응답의 어느 필드로 판별할지. 후보 필드는 `conditions`, `applicability`(현재 법령은 모두 UNVERIFIED), `allowedCodes`가 빈 판정 행 등이다. 이번 작업에서는 정하지 않았다
- [ ] 보완 검색의 변화 수단: 깊이 확장만(기본 ×2) 쓸지, `context`에 제품명·주원료를 넣을지. 문맥을 넣으면 질의가 바뀌므로 C/D 차이에 질의 효과가 섞인다
- [ ] 사유 2(인정번호 조회 NO_MATCH)를 재검색 대상에서 뺄지
- [ ] 병합 응답에서 보완 후보를 최초 후보 뒤에 붙이는 방식이 판정 프롬프트 길이(4096 토큰)를 넘지 않는지, 추가 건수 상한을 둘지
- [ ] 실험 색인 버전(위 기본값으로 고정할지)과 그래프 DB(`.env` 기준 `9ce17d97`) 고정
- [ ] 검색 40건 파일의 `APPROVED` 표시와 검수 보고서의 "승인 전" 중 최종 상태
- [ ] 40건 기준선에서 참고 사례 정답(G04·G05)을 응답 순서로 채점할지, 대상별 순위로 채점할지
