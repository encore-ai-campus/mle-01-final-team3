# AI 추천 문구 API 명세

AI 추천 문구 창에서 쓰는 API다. 추천 결과 형식은 [chatbot_agent_schema.py](../scripts/chatbot_agent_schema.py)를 따른다. 채팅은 이번 범위가 아니라서 메시지를 보내는 API는 없다.

## 1. 호출 순서

1. `POST /reviews/{reviewId}/ra-runs`로 추천을 요청하고 `runId`를 받는다 (202).
2. `GET /review-runs/{runId}`를 2초 → 4초 → 5초 간격으로 조회해 `SUCCEEDED` 또는 `FAILED`를 기다린다.
3. `GET /reviews/{reviewId}`의 `suggestionHistory`에서 같은 `runId`의 결과를 읽는다.
4. 이어서 추천받으려면 1번을 다시 호출한다. 횟수 제한은 없다.
5. 문구를 고르면 `POST /reviews/{reviewId}/ra-runs/{runId}/recheck`로 재심의한다.

모든 주소 앞에 `/api/v1`이 붙는다. 추천 요청·재심의·닫기는 작성자만 할 수 있다 (아니면 403).

## 2. 추천 요청

`POST /reviews/{reviewId}/ra-runs`

```json
{
  "emphasisPoints": ["원재료", "맛"],
  "baseCopy": null,
  "additionalProductInfo": {"MAIN_INGREDIENT": "여주 추출액 100%"}
}
```

| 필드 | 설명 |
|---|---|
| `emphasisPoints` | 강조할 내용. `원재료`, `맛`, `섭취 편의`, `제조 방식`, `제품 특징`, `인정 기능성`(건강기능식품만) |
| `baseCopy` | 바탕 문구. 2,000자까지. 처음부터 새로 추천받으면 `null` |
| `additionalProductInfo` | 사용자가 입력한 제품 정보. 키는 `neededInfo` 코드, 값은 항목당 500자까지 |

- 모든 필드는 선택이며, 본문 없이 요청해도 된다.
- 이전 추천 문구는 보내지 않는다. 백엔드가 저장된 문구를 Agent에 전달한다.
- `[이 내용 빼고 추천받기]`는 해당 항목을 `emphasisPoints`에서 빼고 다시 요청한다.
- `Idempotency-Key` 헤더를 보내면 같은 요청이 두 번 실행되지 않는다.

응답 (202)

```json
{"reviewId": "revw_001", "runId": "run_004", "stage": "RA_SUGGEST", "runStatus": "QUEUED"}
```

| 오류 | 상황 |
|---|---|
| 422 `VALIDATION_ERROR` | 허용되지 않는 값, 빈칸, 길이 초과 |
| 409 `STATE_CONFLICT` | 이미 실행 중이거나 추천을 요청할 수 없는 상태 |

## 3. 추천 결과

`GET /reviews/{reviewId}` 응답에 아래 필드가 추가된다.

```json
{
  "suggestionHistory": [
    {
      "runId": "run_004",
      "runStatus": "SUCCEEDED",
      "emphasisPoints": ["원재료", "맛"],
      "baseCopy": null,
      "suggestion": {
        "outcome": "SUGGESTED",
        "reason": "혈당 관련 표현을 빼고 원재료와 맛을 강조했습니다.",
        "items": [{"text": "추천 문구", "reason": "수정 이유"}],
        "neededInfo": [],
        "excluded": []
      },
      "reply": null,
      "canRecheck": true,
      "error": null,
      "createdAt": "2026-12-17T14:00:00+09:00"
    }
  ],
  "additionalProductInfo": {"MAIN_INGREDIENT": "여주 추출액 100%"}
}
```

- `suggestionHistory`는 최신 보고서에서 받은 추천 기록이며 오래된 순이다. 새로고침한 뒤 창을 복원할 때도 사용한다.
- 두 필드는 작성자에게만 보인다. 다른 담당자에게는 `[]`와 `{}`로 온다.

### 상태별 화면

| 조건 | 화면 |
|---|---|
| `runStatus`가 `QUEUED`, `RUNNING` | 생성 중 |
| `suggestion.outcome`이 `SUGGESTED` | 추천 문구 1~3개 (`items`) |
| `suggestion.outcome`이 `NEEDS_INFO` | 정보 입력칸 (`neededInfo`의 `code`, `label`, `reason`) |
| `suggestion.outcome`이 `SUGGESTION_UNSAFE` | 추천할 문구 없음, 제외 사유 (`excluded`) |
| `reply`가 있음 | 가드레일 안내 (`reason`은 `PRIVACY` 또는 `HARMFUL`, 안내 문구는 `message`) |
| `runStatus`가 `FAILED` | 오류 안내 (`error.message`)와 다시 요청 |

`neededInfo.code`는 `MAIN_INGREDIENT`, `APPROVED_FUNCTION`, `PRODUCT_FEATURE`, `INTAKE_METHOD`, `ORIGIN_MANUFACTURING` 중 하나다.

### 기존 `suggestion` 필드

`GET /reviews/{reviewId}`의 `suggestion`은 가장 최근의 확인 대기 추천이다. 기존 화면을 위해 `text`, `rationale`에 첫 번째 문구를 그대로 담는다. 새 화면은 `suggestionHistory`를 사용한다.

## 4. 재심의

`POST /reviews/{reviewId}/ra-runs/{runId}/recheck`

```json
{"text": "사용자가 고르거나 수정한 문구"}
```

- `runId`는 고른 문구가 들어 있던 추천의 `runId`다. `canRecheck`가 `true`인 추천만 가능하다.
- `text`는 1~2,000자다. 보내지 않으면 첫 번째 문구로 재심의하므로, 고른 문구를 항상 보낸다.
- 이후 추천이 실패하거나 문구 없이 끝나도 앞선 추천 문구로 재심의할 수 있다.
- 재심의를 시작하면 남은 추천은 모두 닫힌다. 다시 요청하면 409다.
- 응답은 추천 요청과 같은 모양이고 `stage`는 `RA_RECHECK`다.

## 5. 닫기

`POST /reviews/{reviewId}/ra-runs/{runId}/dismiss`

확인 대기 추천을 모두 버린다. 이어서 추천받을 때는 호출하지 않는다.

## 6. 버튼 (`allowedActions`)

| 값 | 의미 |
|---|---|
| `RUN_RA` | 추천 요청 가능 |
| `RECHECK_SUGGESTION` | 재심의 가능. 이어서 추천 요청도 가능 |
| `DISMISS_SUGGESTION` | 닫기 가능 |

추천이 실패하면 `RUN_RA`가 포함되므로 새로 요청할 수 있다. `RETRY_RUN`이 함께 있으면 `POST /review-runs/{runId}/retry`로 같은 내용을 다시 시도할 수도 있다.

## 7. 제품 정보 저장

- 추가 제품 정보는 검토 건에 따로 저장한다. 처음 제출한 주원료와 광고 문구는 바뀌지 않는다.
- 추천 실행이 성공하면 저장하고, 다음 추천부터 자동으로 함께 전달한다. 같은 항목을 다시 보내면 새 값으로 바뀐다.
- 가드레일이 거절한 요청의 바탕 문구와 제품 정보는 저장하지 않는다.
