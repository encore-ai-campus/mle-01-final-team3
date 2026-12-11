# Agent 진행 기록 계약 v0.3

심의가 진행되는 동안 화면에 "어디를 찾고, 무엇을 고르고, 무엇을 뺐는지"를 실시간으로 보여주기 위한 약속이다. 같은 기록을 법무팀 보고서의 "AI 추론 과정" 탭과 PDF에서도 다시 쓴다.

## 흐름

```text
검색기 ──진행 기록──▶ Agent 워커 ──POST /internal/v1/review-runs/{runId}/events──▶ 백엔드 저장 ◀──조회── 화면
```

- 검색기는 기록을 **내보내기만** 한다. 순번(`seq`)·`runId`·전송·재시도는 워커가 맡는다.
- 검색기는 검색 함수의 `on_progress(event)` 콜백으로 기록을 넘긴다. 검색기 안에서 LangGraph custom stream(`get_stream_writer()`)을 써도 되지만, 워커와 만나는 곳은 콜백 하나로 통일한다.

## 기록 1건

```json
{
  "step": "LEGAL_TRACE",
  "kind": "DROPPED",
  "status": "DONE",
  "occurredAt": "2026-12-11T10:00:03.812+09:00",
  "data": {
    "node": { "chunkId": "426e03491e10c123:B001:R017", "label": "별표 1 제4호", "title": "거짓·과장" },
    "reason": "LOW_RELEVANCE",
    "detail": "‘과일 그대로’는 원재료 사실 표현"
  }
}
```

| 필드 | 필수 | 설명 |
| --- | --- | --- |
| `step` | O | 아래 단계 코드 |
| `kind` | `LEGAL_TRACE`만 | 아래 세부 종류 |
| `status` | O | `STARTED` · `DONE` · `SKIPPED` · `FAILED` |
| `occurredAt` | O | 일어난 시각 (ISO 8601, 시간대 포함) |
| `data` | - | 단계별 데이터. 16KB 이하 |

## 단계 코드

| `step` | 누가 | 화면 문구 | `data` |
| --- | --- | --- | --- |
| `ACCEPTED` | 워커 | 심의 작업 접수 | 없음 |
| `QUERY_EXPANDED` | 검색기 | 검색어 확장 | `queries: [{rule, text}]` |
| `CANDIDATES_FOUND` | 검색기 | 후보 근거 검색 | `method`(예: `vector_cypher`), `candidates: [후보]` |
| `LEGAL_TRACE` | 검색기 | 법령 탐색 | 아래 세부 종류별 |
| `EVIDENCE_SELECTED` | 검색기 | 근거 확정 | `selected: [후보]` |
| `JUDGING` / `JUDGED` | 워커 | AI 판정 | `JUDGED`: `decision`, `violationCode`, `citedIds` |

`후보` = `{chunkId, kind: LAW|CASE|FACT, label, score, rule}`. `rule`은 어느 검색어로 찾았는지다. 후보는 한 단계에 최대 30개까지 보낸다.

## `LEGAL_TRACE` 세부 종류

| `kind` | 화면 예시 | `data` |
| --- | --- | --- |
| `LOOKING` | 「식품표시광고법」 제8조에서 찾는 중 | `node` |
| `EXAMINING` | 제1호 검토 중 | `node` |
| `HOP` | 제8조 → 시행령 제3조 | `from`, `relation`(`REFERENCES`·`DEFINED_BY`·`PART_OF`), `to` |
| `DROPPED` | 제4호 제외 | `node`, `reason`, `detail` |
| `SELECTED` | 제8조 제1항 선택 | `node`, `reason`, `detail` |

- `LOOKING`: 그래프에서 연결 조항을 찾을 때 출발 조항마다 한 번 보낸다.
- `EXAMINING`: 적용 조건·제품 분류를 검사하는 후보, 시행일·범위·원문을 검사하는 그래프 후보에 보낸다.
- 순서: `LOOKING` → `EXAMINING` → `HOP` 또는 `DROPPED`.
- `HOP`의 `relation`: `DEFINED_BY`는 위반 유형으로 이어진 짝 조항을 붙일 때, `REFERENCES`는 조항이 인용한 다른 조항을 붙일 때다. `REFERENCES`는 검색기 v11부터 나간다(현재 v8).

`node` = `{chunkId, label, title}`. **`chunkId`만 꼭 맞으면 된다.** 법령 → 조 → 항 → 호 → 목 계층은 워커가 청크의 `parent_id`와 별표 1 코드표로 채운다. `label`은 화면 표시용 짧은 이름이다(예: `별표 1 제4호`).

## 사유 코드 (`reason`)

**임시 목록이다.** 새 검색기가 완성되면 실제로 후보를 빼는 기준에 맞춰 다시 정한다. 그전까지 목록에 없는 코드가 와도 백엔드는 거절하지 않고 저장하며, 화면은 "기타 사유"와 `detail`로 보여준다.

| 코드 | 화면 문구 |
| --- | --- |
| `LOW_RELEVANCE` | 광고 문구와 관련이 적음 |
| `PRODUCT_CATEGORY_MISMATCH` | 제품 분류와 맞지 않음 |
| `MISSING_PRODUCT_INFO` | 판단에 필요한 제품 정보가 없음 |
| `CONDITION_NOT_MET` | 조항의 적용 조건에 해당하지 않음 |
| `NOT_IN_FORCE` | 기준일에 시행 중이 아님 |
| `DUPLICATE` | 같은 내용의 근거가 이미 있음 |
| `OUT_OF_SLOTS` | 근거 개수 한도를 넘음 |
| `BEST_MATCH` | (선택) 광고 문구와 가장 잘 맞음 |
| `GRAPH_LINKED` | (선택) 그래프로 연결된 조항 |
| `NOT_RETAINED` | 최종 근거 목록에 남지 않음 |
| `ORIGIN_NOT_SELECTED` | 연결된 출발 조항이 근거로 뽑히지 않음 |
| `OUT_OF_SCOPE` | 검색 범위에 해당하지 않음 |
| `SOURCE_UNVERIFIABLE` | 원문을 확인할 수 없음 |
| `GRAPH_ERROR` | 그래프 후보를 처리하지 못함 |

`detail`은 이 건에만 해당하는 이유를 100자 이내 한 문장으로 쓴 것이다. **검색기가 규칙(문장 틀)으로 만든다.** 판정 모델이 만들지 않는다. 맞는 규칙이 없으면 비워 둔다. 화면에는 코드 문구 다음에 덧붙여 보인다.

문장 틀 예시:

| 사유 | 틀 | 결과 |
| --- | --- | --- |
| `CONDITION_NOT_MET` | `"{조건} 조건에 해당하지 않음"` | 고열량·저영양 식품 조건에 해당하지 않음 |
| `NOT_IN_FORCE` | `"{시행일}부터 시행"` | 2027-01-01부터 시행 |
| `OUT_OF_SLOTS` | `"근거 한도 {n}개 초과"` | 근거 한도 3개 초과 |

## 규칙

1. 진행 기록을 내보내다 실패해도 검색은 계속한다. 기록 때문에 심의가 실패하면 안 된다.
2. 실제로 일어난 순서대로 내보낸다. 화면은 받은 순서대로 그린다.
3. 한 실행에 기록은 최대 300건이다.
4. 원문 전체는 넣지 않는다. 원문은 `chunkId`로 따로 찾는다.
5. `DROPPED`는 화면에 보인 후보(`CANDIDATES_FOUND`)와 그래프로 따라간 후보에만 보낸다. 전부 보내면 300건 한도를 넘는다.

## 결정 기록

| 항목 | 결정 | 이유 |
| --- | --- | --- |
| 전달 방법 | `on_progress` 콜백 | 검색기가 다시 바뀌어도 워커를 고치지 않고, 새 검색기 완성 전에도 기존 검색기로 시험할 수 있다 |
| 사유 코드 목록 | 새 검색기 완성 후 다시 정함 | 새 검색기의 실제 제외 기준을 보고 정해야 한다 |
| `detail` 작성 | 검색기 규칙으로 만듦 | 법무팀이 보는 이유가 사실과 달라지면 안 된다 |
| `FOUND`·`VIOLATION_CANDIDATE` | 뺌 (v0.3) | 묶음은 워커가 `parent_id`로 만들고, 위반 코드는 `JUDGED`에 이미 있다 |
| `LOOKING`·`EXAMINING` | 둠 (v0.3) | 화면이 단계별로 끊기지 않고 이어서 움직이게 하려고 |
| `HOP` | 계속 보냄 (v0.3) | 법 → 시행령 → 별표 1처럼 문서를 건너간 경로를 그리려면 필요하다 |
| 사유 코드 5개 추가 | 기존 9개와 함께 둠 (v0.3) | 검색기가 실제로 쓰는 기준이다 |
