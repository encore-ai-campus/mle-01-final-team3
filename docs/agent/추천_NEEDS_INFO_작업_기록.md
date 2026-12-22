# 추천 결과 NEEDS_INFO·가드레일 사본 점검 작업 기록 (2026-12-22)

**가드레일 이후 원본이 다시 들어오는 경로는 없었다. 추천 최종 검사 뒤 NEEDS_INFO 판단과 skippedInfo 처리는 가드레일 담당 기준대로 미리 만들었고, PR #276의 최종 검사를 `suggest_final_check` 한 곳에 연결하면 동작한다. 최종 검사가 규칙 이름만 줘도 임시 규칙으로 부족한 정보를 정한다.**

- 브랜치: `fix/suggest-needs-info` (main `bb099e6` 기준)
- 배경: 가드레일 담당의 "추천 최종 검사 후 제품 정보 부족 처리 개선"·"가드레일 이후 원본 재참조 확인" 요청, 백엔드 담당의 "skippedInfo에 있는 주장은 빼고 생성, 같은 코드로 다시 NEEDS_INFO 내지 않기" 요청
- 테스트: 작성만 했고 로컬에서 실행하지 않았다. CI에서 확인이 필요하다.
- 운영 기본값(검색 전략·검색기·입력 가드레일 꺼짐)과 판정 모델 재심의 기준은 바꾸지 않았다.

## 1. 가드레일 이후 원본 재참조 점검 🔍

**심의·재심의·추천·재시도 모두 검사된 사본으로 진행한다.** `run_one()`은 작업을 받자마자 가드레일을 거치고, 통과하면 `job = decision.job`으로 사본을 쓴다.

| 경로 | 결과 |
|---|---|
| 최초 심의·재심의 | 검색·판정·그래프 모두 사본 사용 |
| 자체 추천 (`evaluate_suggestion`) | 사본 사용 |
| 챗봇 추천 (`ChatbotAdapter.run_job`) | 사본 사용 |
| 추천 문구 최종 검증 (RunPod 재심의) | 사본을 복사해 문구만 바꿔 검사 |
| 재시도 | 백엔드가 원본 요청을 다시 보내지만, 받을 때마다 가드레일을 다시 거친다 |
| 재시도 시 체크포인터 이어 쓰기 | 이전 실행의 검색 결과(법령 근거)만 재사용하고 광고 원문은 재사용하지 않는다 |

### 확인이 필요한 곳

1. **이전 심의 보고서가 검사 없이 추천 모델로 간다.** 추천 요청에는 `initialReport`와 직전 보고서의 `findings`가 들어가는데, 가드레일은 직전 보고서의 `reviewedText`만 검사한다. 가드레일이 꺼져 있던 시점의 보고서라면 원본 문장이 남아 있을 수 있다. 가드레일 담당과 정해야 한다.
2. **제품명·주원료는 조작 지시를 기록만 하고 지우지 않는다.** 가드레일 담당이 "조작 지시를 제거한 사본 전달"로 고치는 중이다.

## 2. 챗봇이 읽는 작업 칸 정리 ✅

| 칸 | 동작 |
|---|---|
| `message` | 읽지 않는다 (가드레일 검사 밖 자유 글). `baseCopy` → `text` → 기본 문구 순서로 정한다 |
| `citations` | 읽지 않는다 (가드레일 검사 밖) |
| `previousSuggestions` | 읽는다. 백엔드가 보내는 이전 추천 문구(Agent가 만들고 최종 검증을 통과한 문구)로, 같은 문구를 다시 추천하지 않는 데 쓴다 |
| `skippedInfo` | 정해진 정보 코드 5개만 받는다. 그 밖의 값은 버린다 |

처음 수정(`2cc7282`)은 `previousSuggestions`도 비웠는데, 백엔드가 이 칸을 실제로 보낸다는 점을 놓친 분석 실수였다. 다시 읽도록 되돌렸다.

## 3. 추천 최종 검사 뒤 NEEDS_INFO 🧭

판단 규칙은 `src/supervisor/suggestion_info.py` 한 곳에 두고, 자체 추천과 챗봇 추천이 같이 쓴다.

### 결과 처리 기준 (가드레일 담당)

| 상황 | 결과 |
|---|---|
| 검증을 통과한 추천이 하나라도 있음 | SUGGESTED (기존 그대로) |
| 모든 후보가 빠졌고, 이유가 전부 "필요한 제품 정보의 누락" | NEEDS_INFO |
| 판정 모델 부적합, 증빙 필요 주장, 기존 제품 정보와 불일치 등이 하나라도 있음 | SUGGESTION_UNSAFE (기존 그대로) |
| 부족한 정보가 이미 skippedInfo에 있음 | SUGGESTION_UNSAFE (같은 코드로 다시 묻지 않음) |
| 시스템 장애 | 기존 실패 처리 |

이미 본 문구를 다시 낸 것(중복)은 새 판단이 아니므로 NEEDS_INFO 판단에 넣지 않는다.

### 정보를 보완하면 해결되는 짝

| 최종 검사 사유 코드 | 부족한 정보 |
|---|---|
| NEW_FACT (원산지·제조 방식) | ORIGIN_MANUFACTURING |
| NEW_FACT (무첨가·제품 특징) | PRODUCT_FEATURE |
| NEW_NUMBER (함량·용량) | PRODUCT_FEATURE |
| NEW_NUMBER (섭취량·섭취 횟수) | INTAKE_METHOD |
| 원재료 정보 부족 (`MISSING_INGREDIENT`로 가정) | MAIN_INGREDIENT |
| NEW_FUNCTION (건강기능식품만) | APPROVED_FUNCTION |

UNVERIFIED·NEW_PROOF·DISEASE·ABSOLUTE·PERSONAL_INFO·INSTRUCTION은 정보 보완 대상이 아니다. APPROVED_FUNCTION을 받아도 인정번호·원료명·공식 인정 기능성 확인은 최종 검사가 맡는다. Agent는 입력 글만으로 통과시키지 않는다.

### CP35 최종 검사와 맞출 연결 지점

`run_one(..., suggest_final_check=...)`에 최종 검사 함수를 넘기면 판정 모델 재심의 전에 실행한다. 넘기지 않으면 지금과 같다.

```text
suggest_final_check(작업, 추천 문구) → 걸린 문제 목록 (비어 있으면 통과)
문제 하나: {"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING", "conflict": false}
```

- `neededInfo`: 최종 검사가 확인한 부족한 정보. 없으면 정보 부족으로 보지 않는다.
- `conflict`: 제품 정보가 이미 있는데 문구와 맞지 않으면 true → 검증 실패.
- 원재료 부족 코드 이름이 다르면 `suggestion_info.FILLABLE` 표만 고친다.

### 임시 규칙: 최종 검사가 규칙 이름만 줄 때

PR #276의 `check_suggestion()`은 `("NEW_FACT", ...)`처럼 규칙 이름만 돌려준다. 그래서 Agent가 추천 문구와 등록된 제품 정보(제품명·주원료·인정번호·추가 제품 정보)를 함께 보고 부족한 정보를 정한다 (`suggestion_info.describe_problems`).

| 규칙 | 문구에서 찾는 것 | 부족한 정보 |
|---|---|---|
| NEW_FACT | 원산지(국산·제주산 등), 제조 방식(수제·저온 추출 등) | ORIGIN_MANUFACTURING |
| NEW_FACT | 무첨가·천연 표현 | PRODUCT_FEATURE |
| NEW_NUMBER | 섭취 단위 숫자(포·병·회·캡슐 등) | INTAKE_METHOD |
| NEW_NUMBER | 함량·용량 숫자(mg·g·mL·% 등) | PRODUCT_FEATURE |
| NEW_FUNCTION | 건강기능식품이고 확인된 인정 기능성이 없음 | APPROVED_FUNCTION |

- **불일치:** 부족하다고 나온 항목이 이미 입력돼 있으면 불일치로 본다. 제품 정보에 다른 원산지가 있거나("중국산 여주" → "국산"), 같은 원산지를 다른 대상에 붙인 경우("국산 보리" → "국산 원료")도 불일치다. 인정 기능성을 입력했는데도 다시 걸리면 같은 항목을 또 묻지 않는다.
- **찾지 못하면:** 문구에서 해당 표현을 찾지 못하면 정보 부족으로 보지 않는다 (SUGGESTION_UNSAFE).
- **한계:** 문구에 원산지와 무첨가가 함께 있으면 하나만 문제여도 둘 다 묻는다. 표현 패턴은 `src/guardrail/suggestion_check.py`의 공개 패턴(`ORIGIN_RE`·`FACT_RE`·`QUANTITY_RE`)을 그대로 쓴다. 상세 결과(`code`·`neededInfo`·`conflict`)는 가드레일 담당이 후속으로 넣기로 했다.
- 확인된 인정 기능성은 워커가 `confirmed_product_facts()`로 찾은 값(건강기능식품만)을 넘긴다. 확인된 기능성이 있는데도 NEW_FUNCTION이면 인정 범위를 넘은 표현이라 불일치로 본다.

## 4. skippedInfo 처리 🙅

백엔드가 추천 작업에 `skippedInfo`를 넣어 보내기로 했다 (백엔드 작업).

1. **생성 전 정보 확인:** skippedInfo에 든 항목은 부족하다고 묻지 않고 바로 추천을 만든다.
2. **추천 모델 요청:** skippedInfo가 있을 때만 요청에 `skippedInfo`(코드·이름)를 넣고, "그 정보가 있어야 하는 주장은 쓰지 말라"는 문장을 덧붙인다. 자체 추천과 챗봇(OpenAI) 모두 같다.
3. **생성 후 판단:** 부족한 정보가 skippedInfo에 있으면 NEEDS_INFO를 내지 않고 SUGGESTION_UNSAFE로 끝낸다.

## 5. 남은 일 📋

1. (완료, #276 병합 뒤) `AGENT_SUGGEST_FINAL_CHECK=rules`면 `check_suggestion()` 결과가 NEEDS_INFO 판단으로 들어간다 (`suggestion.default_final_check`). 직접 넘긴 `suggest_final_check`가 있으면 그것이 우선이다. skippedInfo 처리는 옮겨진 `review_checks.needed_info()`에 넣었다. 상세 결과가 생기면 Agent의 규칙 이름 해석은 쓰지 않는다.
2. 원재료 정보 부족의 실제 코드 이름을 확인한다.
3. 백엔드: 추천 작업에 `skippedInfo` 포함, 추천 생성 뒤에도 NEEDS_INFO가 올 수 있음을 연동 문서에 반영한다.
4. 1절 "확인이 필요한 곳" 1번을 가드레일 담당과 정한다.
5. 연결 뒤 실제 OpenAI 추천과 RunPod 재심의로 "국산 여주"(CP34-7) 사례를 확인한다 (가드레일 담당 진행 예정).
