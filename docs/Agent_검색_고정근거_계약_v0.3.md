# Agent 검색·고정근거 계약 v0.3

최신 검색기·Supervisor·판정 모델 사이의 계약이다. 기준 구현은 `src/retrieval/evidence_contract.py`, `src/retrieval/search_evidence.py`, `src/supervisor/retrieval_evidence.py`다.

## 요청

`schemaVersion`은 `"1.0"`이다. 요청에는 `requestId`, `runId`, `stage`, `claim`, `product`, `searchTargets`, `filters`, `asOfDate`, `datePolicy`, `topK`, `indexVersion`이 포함된다. `stage`는 `AI_SCREENING`, `RA_SUGGEST`, `RA_RECHECK` 중 하나이고, `datePolicy`는 `IN_FORCE` 또는 `FUTURE_PRECHECK`다. `topK`의 키 집합은 `searchTargets`와 정확히 같아야 한다.

첨부파일 내용은 검색 입력으로 사용하지 않는다. 첨부파일이 포함된 Agent 작업은 Supervisor에서 검색 전에 지원하지 않는 입력으로 실패 처리한다.

## 응답 필드

```text
schemaVersion
requestId
sentenceId
status
asOfDate
datePolicy
indexVersion
targetStatuses
results
failure
```

## 전체 상태

`status`는 `FOUND`, `NO_MATCH`, `PARTIAL`, `FAILED` 중 하나다.

| 상태 | 의미 |
| --- | --- |
| `FOUND` | 요청한 대상 검색이 모두 정상 완료되고 결과가 하나 이상 있다. |
| `NO_MATCH` | 모든 대상 검색이 정상 완료됐지만 결과가 없다. |
| `PARTIAL` | 일부 대상은 성공하고 일부 대상은 실패했다. |
| `FAILED` | 요청한 모든 대상의 검색이 실패했다. |

집계 순서는 `모든 대상 실패 → FAILED`, `일부 대상만 실패 → PARTIAL`, `실패 없음·결과 있음 → FOUND`, `실패 없음·결과 없음 → NO_MATCH`다.

## 대상별 상태

`targetStatuses`의 각 대상은 `FOUND`, `NO_MATCH`, `FAILED` 중 하나이며 `PARTIAL`은 사용하지 않는다. 각 대상은 `status`, `count`, `failure`를 가진다.

```json
{
  "LEGAL_PROVISION": {
    "status": "FOUND",
    "count": 2,
    "failure": null
  },
  "REFERENCE_CASE": {
    "status": "FAILED",
    "count": 0,
    "failure": {
      "code": "TIMEOUT",
      "message": "Search timed out",
      "retryable": true
    }
  }
}
```

## 결과와 실패

`results`는 출처 검증, 중복 제거, 정렬이 끝난 `Evidence` 배열이다. `NO_MATCH`와 `FAILED`에서는 빈 배열이며, `PARTIAL`에서는 성공한 대상의 결과만 포함될 수 있다.

`Evidence`는 `evidenceId`, `evidenceType`, `documentId`, `chunkId`, `documentTitle`, `documentVersion`, `citation`, `quote`, `quoteStartOffset`, `quoteEndOffset`, `source`, `effectiveFrom`, `effectiveTo`, `temporalStatus`, `applicability`, `conditions`, `score`, `factText`, `supportingSources`를 사용한다. 외부 응답의 `evidenceId`는 현재 항상 `null`이며 Supervisor가 판정 모델용 내부 ID를 별도로 만든다.

실패가 있으면 `failure`는 다음 구조다.

```json
{
  "code": "TARGET_FAILURE",
  "failures": [
    {
      "target": "REFERENCE_CASE",
      "code": "TIMEOUT",
      "message": "Search timed out",
      "retryable": true
    }
  ]
}
```

실패가 없으면 `failure`는 `null`이다. 검색기 호출 예외와 응답 형식 오류는 Supervisor에서 `SEARCH_FAILED`로 변환한다.

## 대상별 규칙

- `LEGAL_PROVISION`: 법령·고시 원문 후보다.
- `REFERENCE_CASE`: 처분·참고 사례 후보다.
- `ALLOWED_PHRASE`: 허용 문구 후보다.
- `PRODUCT_FACT`: 확인된 제품 사실이다. 원문 레코드나 색인이 없으면 `NO_MATCH`로 숨기지 않고 대상 `FAILED`와 `SOURCE_NOT_FOUND`를 반환한다.
- 검색 단계의 `applicability`는 기본적으로 `UNVERIFIED` 또는 `CANDIDATE`다. 검색 결과만으로 법적 적용 여부를 확정하지 않는다.
- 그래프의 `CANDIDATE`·`UNVERIFIED` 관계는 판정 근거에서 제외한다.

## Supervisor 변환

검색기 `status`는 내부 결과로 전달하고, `targetStatuses[target].status`는 내부 대상 상태로 변환한다. 검색기 `results`는 내부 근거 목록으로 변환한다. 법령 대상이 `FOUND`가 아니거나 법령 인용 근거가 없으면 성공 보고서를 만들지 않고 `NO_EVIDENCE`로 처리한다. 사례만 `FOUND`이고 법령이 `NO_MATCH` 또는 `FAILED`인 경우도 법적 근거 부족으로 처리한다.

## 고정 근거와 평가

`origin=RETRIEVED`는 실제 검색 후보와 순서를 보존하고, `origin=ORACLE`은 검수 정답 근거다. `snapshotId`와 `sampleId`로 표본을 연결한다. `NO_MATCH`는 정상 검색 후 결과 없음으로 집계하고, `PARTIAL`과 `FAILED`는 실패 대상과 오류 코드를 함께 기록한다. `corpusVersion`과 `policyVersion`은 평가·내부 실행 기록에만 사용하며 현재 `SearchResult` 외부 필드는 아니다.

## 상태별 처리

| 상황 | 상태 | 처리 |
| --- | --- | --- |
| 모든 대상 정상 검색, 결과 있음 | `FOUND` | `results`를 판정 입력으로 전달한다. |
| 모든 대상 정상 검색, 결과 없음 | `NO_MATCH` | 필요하면 `NO_EVIDENCE`로 처리한다. |
| 일부 성공, 일부 실패 | `PARTIAL` | 성공 결과와 `failure.failures[]`를 함께 보존한다. 필수 법령 대상 실패 시 `SEARCH_FAILED`다. |
| 모든 대상 실패 | `FAILED` | 판정을 중단하고 `SEARCH_FAILED`를 통지한다. |

## 현재 구현과의 차이 및 적용 제한

아래 항목은 이 계약이 요구하는 동작과 현재 코드의 차이다. 이 문서는 계약의 기준을 유지하며, 아래 제한을 해소하기 전까지는 현재 구현이 계약을 완전히 충족한다고 보지 않는다.

1. `ALLOWED_PHRASE`는 계약상 검색 대상이지만 Supervisor의 기본 검색 요청에는 포함되지 않는다. 현재 `src/supervisor/retrieval_evidence.py`의 기본 대상은 `LEGAL_PROVISION`과 `REFERENCE_CASE`이며, 검색기의 색인 대상도 이 두 유형이다.

2. `PRODUCT_FACT`는 인정번호가 있고 제품 분류가 `HEALTH_FUNCTIONAL_FOOD`인 경우에만 Supervisor 요청에 추가된다. 요청에 `PRODUCT_FACT`가 명시되어도 Supervisor가 대상 목록을 자체 생성하는 과정에서 누락될 수 있다. 검색기 자체는 원본 레코드·색인이 없을 때 `SOURCE_NOT_FOUND`와 대상 `FAILED`를 반환한다.

3. 검색기 응답의 대상별 `failure`와 전체 `failure.failures[]`는 Supervisor 변환 모델에서 보존되지 않는다. 현재 Supervisor는 대상 상태를 상태 문자열로 축약하고, 검색기 실패 상세는 로그에만 남긴 뒤 완료 통지에는 `SEARCH_FAILED`를 사용한다. 계약상 실패 대상, 오류 코드, 메시지, 재시도 가능 여부를 보존해야 한다.

4. `applicability` 필터가 제품 사실에만 적용된다. 현재 Supervisor는 `PRODUCT_FACT`가 `CONFIRMED`가 아니면 제외하지만, 법령·사례의 `CANDIDATE`·`UNVERIFIED` 결과는 변환 결과에 남을 수 있다. 계약상 검색 단계에서 확정되지 않은 그래프·검색 근거는 판정 근거에서 제외해야 한다.

5. Supervisor가 생성하는 검색 요청에는 `indexVersion` 키가 명시적으로 들어가지 않는다. 경계 모델에서는 해당 필드가 `None`으로 기본 처리되지만, 계약 요청에는 `indexVersion`을 포함해야 한다.

6. 검색기 응답의 일부 근거 메타데이터가 Supervisor 내부 판정 형식으로 변환될 때 소실된다. 현재 `score`, `quoteStartOffset`, `quoteEndOffset`, `effectiveTo`, `temporalStatus`, `applicability`가 판정 입력에 그대로 전달되지 않는다. 외부 `Evidence` 계약의 원문과 위치·시점·적용성 정보를 보존해야 한다.

7. `PARTIAL` 응답은 상태와 성공 결과는 전달되지만, Supervisor 변환 뒤 실패 대상별 상세가 남지 않는다. 필수 법령 대상 실패 시 `SEARCH_FAILED`로 중단하는 정책은 적용되지만, 계약상 성공 결과와 `failure.failures[]`를 함께 보존해야 한다.

8. 따라서 현재 구현에서의 우선 확인 항목은 다음과 같다.

   - `ALLOWED_PHRASE` 검색 경로와 기본 요청 대상 추가
   - 명시된 `PRODUCT_FACT` 대상의 누락 방지 및 `SOURCE_NOT_FOUND` 보존
   - 대상별·전체 실패 상세의 Supervisor 변환 보존
   - 법령·사례의 `CANDIDATE`·`UNVERIFIED` 판정 입력 제외
   - 요청의 `indexVersion` 명시 전달
   - Evidence 메타데이터와 `PARTIAL` 실패 정보의 내부 형식 보존
