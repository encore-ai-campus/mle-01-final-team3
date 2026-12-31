# AI 추천 문구 API 명세

AI 추천 문구 창에서 쓰는 API다. 추천 결과 형식은 [chatbot_agent_schema.py](../../scripts/chatbot_agent_schema.py)를 따른다. 채팅은 이번 범위가 아니라서 메시지를 보내는 API는 없다.

## 1. 호출 순서

1. `POST /reviews/{reviewId}/ra-runs`로 추천을 요청하고 `runId`를 받는다 (202).
2. `GET /review-runs/{runId}`를 2초 → 4초 → 5초 간격으로 조회해 `SUCCEEDED` 또는 `FAILED`를 기다린다.
   진행 단계를 보여 주려면 같은 간격으로 `GET /review-runs/{runId}/events`를 조회한다 (9장). 이 응답에도 `runStatus`가 있어 하나만 조회해도 된다.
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
  "additionalProductInfo": {"MAIN_INGREDIENT": "여주 추출액 100%"},
  "skippedInfo": []
}
```

| 필드 | 설명 |
|---|---|
| `emphasisPoints` | 강조할 내용. `원재료`, `맛`, `섭취 편의`, `제조 방식`, `제품 특징`, `인정 기능성`(건강기능식품만) |
| `baseCopy` | 바탕 문구. 2,000자까지. 처음부터 새로 추천받으면 `null` |
| `additionalProductInfo` | 사용자가 입력한 제품 정보. 키는 `neededInfo` 코드, 값은 항목당 500자까지 |
| `skippedInfo` | `[이 내용 빼고 추천받기]`로 뺀 `neededInfo` 코드. Agent에 전달해 그 정보에 기대는 주장을 빼고 만들게 하고, 요청 말풍선 복원에도 사용 |

- 모든 필드는 선택이며, 본문 없이 요청해도 된다.
- 이전 추천 문구는 보내지 않는다. 백엔드가 저장된 문구를 Agent에 전달한다.
- `[이 내용 빼고 추천받기]`는 해당 항목을 `emphasisPoints`에서 빼고, 코드를 `skippedInfo`에 넣어 다시 요청한다.
- 뺀 정보는 다음 추천에도 이어서 보낸다. 그 정보를 입력하거나 강조할 내용으로 다시 고르면 `skippedInfo`에서 지운다.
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
      "additionalProductInfo": {},
      "skippedInfo": [],
      "suggestion": {
        "outcome": "SUGGESTED",
        "reason": "혈당 관련 표현을 빼고 원재료와 맛을 강조했습니다.",
        "items": [{"text": "추천 문구", "reason": "수정 이유"}],
        "neededInfo": [],
        "excluded": []
      },
      "reply": null,
      "canRecheck": true,
      "draft": {"itemIndex": 0, "text": "수정하던 문구"},
      "error": null,
      "createdAt": "2026-12-17T14:00:00+09:00",
      "finishedAt": "2026-12-17T14:00:14+09:00"
    }
  ],
  "additionalProductInfo": {"MAIN_INGREDIENT": "여주 추출액 100%"}
}
```

- `suggestionHistory`는 최신 보고서에서 받은 추천 기록이며 오래된 순이다. 새로고침한 뒤 창을 복원할 때도 사용한다.
- 기록 안의 `additionalProductInfo`는 그 요청에서 입력한 값이고, 바깥의 `additionalProductInfo`는 검토 건에 저장된 전체 값이다.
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

## 8. 진짜 Agent 없이 확인하기

추천 문구 가짜 Agent를 켜면 상태별 화면을 모두 확인할 수 있다. 진짜 Agent 접수 서버와 워커를 끄고, 백엔드를 켠 상태에서 `src/backend` 폴더에서 실행한다.

```bash
uv run python -m app.mock_agent_suggest_dev          # 정보가 없으면 되묻고, 있으면 문구 3개
uv run python -m app.mock_agent_suggest_dev unsafe   # 원하는 결과를 지정
```

| 옵션 | 결과 |
|---|---|
| `auto` (기본) | 강조할 내용에 필요한 제품 정보가 없으면 `NEEDS_INFO`, 있으면 문구 3개 |
| `three`, `one` | 추천 문구 3개, 1개 |
| `info` | 제품 정보 부족 |
| `unsafe` | 통과한 문구 없음 |
| `privacy`, `harmful` | 가드레일 거절 |
| `failed` | 시스템 오류 |
| `silent` | 180초 뒤 시간 초과 |

- 옵션을 바꾸려면 `Ctrl + C`로 끄고 다시 실행한다.
- 심의와 재심의 결과는 항상 부적합이다. 보고서와 추천 문구에는 `[테스트]`가 붙는다.
- 백엔드가 공유 DB에 연결되어 있으면 테스트 검토 건도 공유 DB에 저장된다.
- 진행 단계(9장)도 1.5초 간격으로 보낸다.

## 9. 진행 단계 표시

`GET /review-runs/{runId}/events?afterSeq=0`

```json
{
  "runId": "run_004",
  "runStatus": "RUNNING",
  "items": [
    {"seq": 1, "step": "ACCEPTED", "status": "DONE", "occurredAt": "2026-12-17T14:00:01+09:00"},
    {"seq": 2, "step": "SUGGEST_ANALYZING", "status": "STARTED", "occurredAt": "2026-12-17T14:00:02+09:00", "data": {"expressions": ["혈당 관리에 도움을 주는"]}},
    {"seq": 3, "step": "SUGGEST_WRITING", "status": "STARTED", "occurredAt": "2026-12-17T14:00:03+09:00", "data": {"count": 3}},
    {"seq": 4, "step": "SUGGEST_CHECKING", "status": "STARTED", "occurredAt": "2026-12-17T14:00:08+09:00", "data": {"current": 1, "total": 3}}
  ],
  "lastSeq": 4
}
```

| `step` | 화면 문구 | 아래 설명 | 값 |
|---|---|---|---|
| `ACCEPTED` | 요청 내용 확인 | 강조할 내용: 원재료, 맛 | 기록의 `emphasisPoints` |
| `SUGGEST_ANALYZING` | 위반 표현 확인 | 제외할 표현: '혈당 관리에 도움을 주는' | `data.expressions` |
| `SUGGEST_WRITING` | 문구 3개 작성 | 없음 | `data.count` |
| `SUGGEST_DRAFT` | 문구 작성 중 | 문구 자리만 표시 | `data.count` (원문 없음) |
| `SUGGEST_CHECKING` | 작성한 문구 검증 | 위반 표현이 남아 있는지 확인하고 있습니다. (2/3) | `data.current`, `data.total`, `data.result`. `data.text`는 통과한 문구를 작성자가 볼 때만 |

원문을 보여 주는 조건은 [진행 기록 계약](실시간_경로추적_진행기록_계약.md)을 따른다.

시안에서 첫 단계 이름이 달라지는 경우는 요청 내용으로 구분한다. 이때 `SUGGEST_ANALYZING`은 표시하지 않아 3단계가 된다.

| 요청 | 첫 단계 문구 | 아래 설명 |
|---|---|---|
| `additionalProductInfo`가 있음 | 제품 정보 확인 | 주원료: 여주 추출액 100% |
| 앞선 추천이 있음 | 앞선 추천 내용 확인 | 바탕 문구와 앞에서 추천한 문구 3개 (`baseCopy`, 앞선 기록의 `items` 수) |

완료 후 `진행 과정 보기 · 4단계 완료 · 14초`는 같은 API로 기록을 다시 조회하고, 걸린 시간은 `createdAt`과 `finishedAt`의 차이로 계산한다. 검증 결과의 전체 개수는 `items`와 `excluded`를 더한 값이다 (예: 3개 중 2개 통과).

- 가장 마지막에 온 `step`을 현재 단계로 표시하고, 그 앞 단계는 완료로 표시한다.
- 검증에서 탈락하면 문구를 다시 작성하므로 `SUGGEST_WRITING`과 `SUGGEST_CHECKING`은 반복될 수 있다.
- `data`가 없으면 설명 없이 단계 이름만 표시한다. 개수를 모르면 "문구 작성"으로 표시한다.
- 경과 시간은 `suggestionHistory`의 `createdAt`부터 화면에서 계산한다.
- 다음 조회에는 `lastSeq`를 `afterSeq`로 보내면 새 기록만 받는다. 단계가 빨리 바뀌므로 추천 중에는 1~2초 간격 조회를 권장한다.
- 실행이 끝났는지는 단계가 아니라 `runStatus`로 확인한다.
- 기록이 하나도 오지 않아도 추천은 정상적으로 진행된다. 이때는 단계 없이 "추천 문구를 만들고 있습니다"만 표시한다.

## 10. 중지

`POST /review-runs/{runId}/stop`

- 추천 실행만 중지할 수 있고 작성자만 가능하다. 본문은 없다.
- 성공하면 200이고 `runStatus`는 `FAILED`, `error.code`는 `STOPPED_BY_USER`다. 오류 화면이 아니라 "중지했습니다"로 표시한다.
- 중지하면 바로 다시 추천을 요청할 수 있고, 앞선 추천 문구도 그대로 사용할 수 있다.
- 중지하기 직전에 결과가 나왔으면 409다. `GET /reviews/{reviewId}`를 다시 조회해 결과를 표시한다.

## 11. 수정하던 문구 저장

`PUT /reviews/{reviewId}/ra-runs/{runId}/draft`

```json
{"itemIndex": 0, "text": "수정하던 문구"}
```

- 창을 닫았다가 다시 열거나 다른 컴퓨터에서 열어도 선택한 문구와 입력란을 복원할 수 있다. 응답은 204다.
- `itemIndex`는 고른 문구의 순서(0부터)다. `text`는 2,000자까지이고 빈칸도 저장된다.
- 문구를 선택했을 때, 입력을 멈추고 1초 정도 지났을 때, 창을 닫을 때 호출하는 것을 권장한다.
- 검토 건마다 마지막 하나만 저장되고 `suggestionHistory`의 `draft`로 조회한다. 재심의하면 사라진다.

## 12. 시안 화면별 API

| 시안 화면 | API와 값 |
|---|---|
| 강조할 내용 선택 | 화면에서 처리. `인정 기능성`은 건강기능식품만 표시 |
| 추천 생성 중, 오래 걸림 | 9장. 경과 시간과 지연 안내는 화면에서 계산 |
| 중지 | 10장. `같은 내용으로 다시 추천받기`는 기록의 요청 값을 그대로 다시 전송 |
| 창을 닫고 진행 중 | 마지막 기록의 `runStatus`가 `QUEUED`, `RUNNING`이면 "추천 문구 생성 중" |
| 추천 도착 | 마지막 기록의 `items` 수. 알림도 함께 발송 |
| 추천 문구와 하위 설명(원재료 중심 등) | `items[].text`, `items[].reason` |
| 일부만 통과, 추천할 문구 없음 | `excluded` |
| 제품 정보 필요 | `neededInfo`. 안내 문장은 `reason`, 입력칸 이름은 `label` |
| 이어서 추천받기 | `입력란의 문구를 바탕으로`는 `baseCopy`에 입력란 내용, `처음부터 새로`는 `null` |
| 이전에 추천받은 문구 복원 | `suggestionHistory`, `draft`, `createdAt` |
| 오른쪽 심의 정보 | `GET /reviews/{reviewId}`의 `report`, `mainIngredients`, `additionalProductInfo` |
| 재심의 확인과 요청 실패 | 4장 |
| 재심의 진행 중 | 재심의 `runId`로 9장의 API 조회 (아래 표) |
| 다른 담당자의 보고서 | `allowedActions`가 `[]` |

재심의 진행 단계

| 시안 문구 | `step` |
|---|---|
| 문구 등록 | `ACCEPTED` |
| 관련 법령 확인 | `QUERY_EXPANDED`, `CANDIDATES_FOUND`, `LEGAL_TRACE`, `EVIDENCE_SELECTED` |
| 위반 여부 판단 | `JUDGING` |
| 보고서 작성 | `JUDGED` |

시안에 있지만 제공하지 않는 값

- **포장(1포 100ml):** 검토 요청에서 입력받지 않는 정보라 저장된 값이 없다. 표시하지 않는다.
- **채팅 답변:** 이번 범위가 아니다. 입력칸만 표시한다.
