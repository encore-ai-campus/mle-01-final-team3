# 근거 부족 규칙 3번(적용 조건·예외 부족) 후보 — 검색 응답 필드 기준 (2026-12-06)

대상: 전체 팀원(검색·모델·지식추출·Supervisor·평가셋). 근거: [실험 계약 §3](cot_react_experiment_contract.md) · [64건 최초 검색 고정](cot_react_judge_val64_initial_search_2026-12-06.md).

## 0. 요약

- 현재 규칙 v1(1: 법령 NO_MATCH·조항 위치 없음, 2: 제품 사실 NO_MATCH)은 판정 검증 64건 중 **0건** 발동한다. 이대로면 **C=A, D=B**다.
- 응답 필드만으로 만든 규칙 3번 후보 4개를 64건에 적용했다. 놓친 근거를 실제로 골라내는 규칙은 **R3b(별표 1 호 머리행만 있고 목 행이 없음)** 하나다. 발동 13/64건, 발동 행 중 정답 근거 누락 11/12건(기준선 35/59).
- 기존 보완 검색 수단(깊이 확장·질의 문맥 추가)으로는 놓친 근거가 거의 들어오지 않았다. R3b 발동·누락 11행 중 회복 0~1행이다.
- 그래서 검색에 **구조 조회(머리행만 받은 호의 목 행을 직접 붙이기)**를 추가했다(§5). R3b 발동·누락 11행 중 **3행이 놓친 목 행을 받았고 2행은 정답 근거가 다 채워졌다**. 행당 추가 후보는 평균 6.8개다. 나머지 8행은 이 방식으로도 회복되지 않는다.
- 월요일에 정할 것: C/D의 규칙 3번을 **R3b + 구조 조회**로 할지. 기대 효과는 64건 중 2~3행 수준이다.

## 1. 원칙

- 규칙은 **최초 검색 응답**과 그 응답을 운영 경로(`search_from_retrieval`)로 바꾼 판정 입력만으로 참·거짓이 정해진다. 정답(`evidenceIds`, `decision`)은 규칙 조건에 쓰지 않는다.
- 아래 "정답 누락 행 포착"과 "회복" 수치는 규칙을 **고르기 위한 사후 진단**이다. 검증 구간이라 허용되며, Test는 쓰지 않았다.

## 2. 필드 분포 (64건, 후보 627개 중 법령 433개)

| 필드 | 분포 | 규칙에 쓸 수 있나 |
| --- | --- | --- |
| `applicability` | 법령·사례 전부 `UNVERIFIED` | ✗ 항상 같은 값 |
| `temporalStatus` | 전부 `UNKNOWN` | ✗ 항상 같은 값 |
| `conditions` | 법령 433개 중 3개만 값 있음 | ✗ 거의 비어 있음 |
| `citation` | 법령: 별표 1 행 241, 기타 별표 22, 본문 조항 169, 빈 값 1 / 사례: 전부 빈 값 | ○ 판정 행과 본문 조항 구분 |
| `supportingSources` | 법령 113개(그래프 짝 조항) | △ 이번 후보에는 안 씀 |
| `allowedCodes`(판정 입력에서 계산) | 법령 334개 있음, 99개 빈 값. 별표 1 호 머리행은 그 호의 목 코드 전부(예: 5-가~5-카)를 가짐 | ○ 목 행(코드 1개)과 호 머리행(코드 여러 개) 구분 |
| `quote` | 청크 원문 전체 | ○ 참조 조항·단서 문구 |

## 3. 규칙 후보와 64건 발동

| 규칙 | 판별 필드·조건 | 부족 대상 | 발동 (승인 24 / AI 40) | 발동 행 중 정답 누락 | 정답 누락 행 포착 |
| --- | --- | --- | --- | --- | --- |
| (기준선) | — | — | — | 35/59 (승인 12/19, AI 23/40) | — |
| R3a 참조 조항 미동반 | 판정 행 `quote`가 "「법명」 제N조"·"제N조"를 가리키는데 해당 조항이 결과 `citation`에 없음 | LEGAL_PROVISION | 9/24 · 17/40 | 13/25 | 13/35 |
| **R3b 호 머리행만 있음** | 판정 행 중 `allowedCodes`가 여러 개(호 머리행)인데 같은 호의 목 행(`allowedCodes` 1개)이 결과에 없음 | LEGAL_PROVISION | **4/24 · 9/40** | **11/12** | 11/35 |
| R3c 판정 행 호 분산 | 상위 3개 목 단위 판정 행의 코드 앞 숫자(호)가 3개 이상 | LEGAL_PROVISION | 7/24 · 11/40 | 8/15 | 8/35 |
| R3d 단서 조항 포함 | 상위 3개 판정 행 `quote`에 "다만"과 "제외"가 함께 있음 | LEGAL_PROVISION | 12/24 · 14/40 | 12/24 | 12/35 |
| R3a∪b∪c∪d | 하나라도 발동 | LEGAL_PROVISION | 20/24 · 30/40 | 26/45 | 26/35 |

- "발동 행 중 정답 누락"의 분모는 발동 행 중 정답 근거가 있는 행이다(승인 5건은 정답 근거가 비어 있음).
- R3a·R3c·R3d는 발동 행의 정답 누락 비율이 50% 안팎으로 기준선(59%)과 비슷하다. 놓친 행을 골라내지 못한다. 합집합은 78% 행에서 발동해 비용만 커진다.
- R3b만 기준선보다 확실히 높다(11/12). 다만 놓친 행 35건 중 11건만 잡는다.

## 4. 보완 검색으로 근거가 들어오나 (진단)

64건 모두에 법령 보완 검색을 1회씩 실행했다. 이 결과는 진단용이며 C/D 결과가 아니다. 표의 값은 "규칙이 발동하고 정답 근거를 놓친 행" 중 보완 뒤 상태다.

| 보완 수단 (모두 `supplementary_search`, 최초 색인 고정) | R3b 발동·누락 11행: 다 채워짐 / 일부라도 들어옴 | R3a∪b∪c∪d 누락 26행: 다 채워짐 / 일부 | 행당 추가 후보 |
| --- | --- | --- | --- |
| 깊이만 ×2 (topK 10, 현재 기본값) | 0/11 · 0/11 | 0/26 · 1/26 | +5.0 |
| 깊이 ×4 (topK 20) | 0/11 · 0/11 | 1/26 · 3/26 | +15.0 |
| topK 10 + 문맥 = 1위 판정 행 본문 | 1/11 · 1/11 | 4/26 · 5/26 | +9.2 |
| topK 10 + 문맥 = R3a가 찾은 참조 조항 이름 | (R3a 행만) 0/13 · 1/13 | — | +8.8 |
| **구조 조회: R3b 머리행의 목 행** (`annex_item_search`, §5) | **2/11 · 3/11** | (R3b 행만) | +6.8 (최대 15) |

- 검색기는 결정적이고 필터는 `chunkTypes`만 지원한다. 그래서 바꿀 수 있는 수단은 깊이와 질의 문맥뿐이다.
- 깊이를 늘리면 같은 질의의 하위 순위만 더 붙어서, 놓친 조항(시행령 별표 1 목 행, 시행령 제2조)이 거의 올라오지 않는다.
- 문맥을 넣으면 질의가 바뀐다. 그러면 C/D 차이에 "질의 변경 효과"가 섞인다(검색 준비 문서 §6 합의 항목).
- 추가 후보가 많으면(topK 20이면 +15) 판정 프롬프트 길이(4096 토큰)를 넘을 수 있다.

## 5. 보완 수단 추가: 머리행만 받은 호의 목 행 구조 조회 (구현·진단 완료)

**구현** (기존 `search_evidence()` 동작은 바꾸지 않고 추가만 했다)

- `EvidenceSearchService.annex_items(request, head_chunk_ids)` ([src/retrieval/search_evidence.py](../../src/retrieval/search_evidence.py))
  - 질의 유사도를 쓰지 않는다. 별표 1 코드표에서 머리행과 같은 문서이고, 머리행이 허용하는 코드 중 하나만 가진 청크(목 행)를 청크 ID 순서로 고른다.
  - 그래프 짝 조항과 같은 날짜·범위 정책과 원문 검증을 거친다. `supportingSources`에는 출발한 머리행이 들어간다.
  - 요청은 `LEGAL_PROVISION`만 받는다.
- `annex_item_search(lookup, initial_request, initial_response, head_chunk_ids)` ([src/retrieval/search_snapshot.py](../../src/retrieval/search_snapshot.py))
  - `supplementary_search`와 같은 규칙을 따른다: `:retry1`, 같은 입력·기준일·색인, 최대 1회.
  - 머리행은 최초 법령 결과에 있던 것만 받는다. 반환값도 `supplementary_search`와 같은 (보완 요청, 보완 응답, 병합 응답)이다.
  - Supervisor는 R3b가 내준 `headChunkIds`를 넘기면 된다.
- 테스트: [tests/test_annex_item_lookup.py](../../tests/test_annex_item_lookup.py) 5건. 같은 문서·같은 호만, 머리행 아닌 청크는 NO_MATCH, 다른 대상 거부, 최초 순서 보존·색인 고정, 최초 결과에 없는 머리행 거부를 확인한다. 기존 검색·스냅샷·그래프·계약 테스트도 통과했다(기존 Windows 경로 길이 실패 1건 제외).

**64건 진단** (R3b 발동 13행에 구조 조회 1회)

| 표본 | 구분 | 머리행만 받은 호 | 추가 후보 | 들어온 정답 근거 | 정답 근거 전부 |
| --- | --- | --- | ---: | --- | --- |
| M0271 | 승인·부적합 | 1 | 4 | 별표 1 1-나 | 아니오 → **예** |
| SYN-CP06-G78-01 | AI·부적합 | 2, 7 | 6 | 별표 1 7-가 | 아니오 → **예** |
| SYN-CP06-G30-02 | AI·적합 | 2, 4 | 9 | 별표 1 4-다 | 아니오 → 아니오 (시행령 제2조 제1호 여전히 없음) |
| 나머지 8행 | | | 4~15 | 없음 | 그대로 |

- 회복하지 못한 8행에서 놓친 근거는 머리행 호와 다른 호에 있다(예: 머리행 1호, 정답 4-라). AI 적합 정답 행이 요구하는 시행령 제2조 제1호는 별표 행이 아니라 이 방식으로는 못 가져온다. 최초 검색 순위 자체의 문제라 보완 검색 범위 밖이다.
- 추가 후보가 많은 행이 있다. 5호 머리행이면 목 11개가 붙는다. 판정 프롬프트 길이(4096 토큰)를 C/D 실행 전에 확인해야 한다.

## 6. 추천과 한계

**추천**
1. 발동 규칙은 **R3b 하나**. 놓친 행을 실제로 골라내는 유일한 후보이고, 발동률 20%(13/64)라 비용이 제한된다.
2. 보완 수단은 **구조 조회(`annex_item_search`)**. 시험한 수단 중 회복이 가장 많다(3/11, 전부 회복 2/11). 질의를 바꾸지 않아서 C/D 차이에 질의 변경 효과가 섞이지 않는다.
3. 기대치를 미리 공유한다. C/D에서 근거가 실제로 달라지는 표본은 64건 중 13건(보완 실행)이고, 정답 근거가 새로 들어오는 표본은 3건이다. 그래서 C/D와 A/B의 판정 차이는 작을 가능성이 크다. 이 결과 자체가 "제한된 ReAct의 효과 상한"에 대한 근거다.

**한계**
- 소표본이다(승인 24, AI 40). 1~2건 차이는 잡음일 수 있다.
- AI 40건 정답은 proxy(사람 GOLD 아님)라서 승인 24건과 나눠 표기했다.
- Test는 쓰지 않았다.
- "정답 근거 도달"은 판정 정확도가 아니다. 모델은 정답 근거 없이도 맞게 판정할 수 있고, 근거가 있어도 틀릴 수 있다.

**최종 채택은 Supervisor 담당과 함께 정한다.** 규칙 구현 위치(Supervisor 분기)와 재검색 횟수·실패 처리는 Supervisor 담당 몫이다.

## 7. 재현

```powershell
uv run python -m scripts.probe_cp07_supplementary_search --run-dir data/data_evaluation/cot_react/judge_cp07_val64 --legal-top-k 10 20
```
```powershell
uv run python -m scripts.probe_cp07_supplementary_search --run-dir data/data_evaluation/cot_react/judge_cp07_val64 --legal-top-k 10 --context-mode top_judgment_quote
```
```powershell
uv run python -m scripts.probe_cp07_supplementary_search --run-dir data/data_evaluation/cot_react/judge_cp07_val64 --legal-top-k 10 --context-mode referenced_provisions
```
```powershell
uv run python -m scripts.probe_cp07_supplementary_search --run-dir data/data_evaluation/cot_react/judge_cp07_val64 --annex-items
```
```powershell
uv run python -m scripts.check_cp07_initial_search --run-dir data/data_evaluation/cot_react/judge_cp07_val64 --answer-dir data/data_evaluation/cp07_final/tasks/CP07_team_judge_synthetic_validation_AI_VERIFIED/answer_key
```

| 파일 | 내용 |
| --- | --- |
| [`scripts/cp07_evidence_gap_rules.py`](../../scripts/cp07_evidence_gap_rules.py) | R3a~R3d 판별 (응답 필드만, 정답 미사용) |
| [`scripts/probe_cp07_supplementary_search.py`](../../scripts/probe_cp07_supplementary_search.py) | 64건 보완 검색 진단 (깊이·문맥 변형) |
| [`scripts/check_cp07_initial_search.py`](../../scripts/check_cp07_initial_search.py) | 표본별 `retryR3a`~`retryR3d` 열, 규칙별 포착·회복 집계 |
| `src/retrieval/search_evidence.py` `annex_items`, `src/retrieval/search_snapshot.py` `annex_item_search` | 구조 조회 보완 (추가만, 기존 검색 동작 불변) |
| [`tests/test_annex_item_lookup.py`](../../tests/test_annex_item_lookup.py) | 구조 조회 테스트 5건 |
| `data/data_evaluation/cot_react/judge_cp07_val64/diagnostics/` | 보완 검색 진단 원문 5개(깊이 2·문맥 2·구조 조회 1)와 manifest |
| `…/judge_cp07_val64/initial_search_check.json` (`gapRules`), `initial_search_per_sample.csv` | 규칙 집계와 표본별 값 |
