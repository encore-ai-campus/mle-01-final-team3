# Agent 검색 인터페이스와 고정 근거 형식

2026-12-01 · v0.1 팀 검토안

최초 심의와 재심의에서 검색 도구가 반환하는 근거를 한 형식으로 맞춘다. 판정 실험은 문장마다 모델에 전달한 후보의 ID·본문·순서를 JSONL에 저장하고, Baseline과 LoRA에 같은 파일을 사용한다. 적용 범위는 Supervisor, 검색 어댑터, 판정 모델 사이의 내부 계약이다. 백엔드 완료 통지는 기존 계약(설계서 v5.5)으로 조립한다. [Agent 연동 합의와 역할](https://app.notion.com/p/42439f4314c48073af31e0c0097563c8) · [백엔드 완료 통지](백엔드_검토흐름_Agent연동.md#4-agent--백엔드-완료-통지-예시)

## 백엔드 작업 요청

백엔드는 세 단계 모두 `POST /internal/v1/review-jobs`에 JSON을 보낸다. `schemaVersion`은 문자열 `"1.0"`이다. 공통 필드는 `runId`, `reviewId`, `stage`, `title`, `productCategory`, `channel`, `mainIngredients`, `text`, `attachments`와 아래 표의 보고서·법무 필드다. 원료나 첨부가 없으면 배열은 `[]`다. 첨부 항목은 `attachmentId`, `filename`, 짧은 유효기간의 서명 `url`을 갖는다. [작업 요청 생성 코드](../src/backend/app/reviews/runs.py#L150) · [백엔드 요청 계약](백엔드_검토흐름_Agent연동.md#3-백엔드--agent-작업-요청-예시)

| 단계 | `text` | `baseReportRunId` / `baseReport` | `initialReport` | `legalOpinion` | Supervisor 동작 |
| --- | --- | --- | --- | --- | --- |
| `AI_SCREENING` | 처음 제출한 광고 문구 | 둘 다 `null` | `null` | `null` | 대상 문장을 나눠 검색 후 판정한다. |
| `RA_SUGGEST` | 처음 제출한 광고 문구 | 최신 보고서의 실행 ID와 보고서 | 최신 버전이 v2 이상이면 최초 AI 심의 보고서 v1, 최신이 v1이면 `null` | 최신 보고서에 전송 완료된 법무 의견이 있으면 의견 문자열, 없으면 `null` | 보고서와 법무 의견으로 대안 문구를 생성한다. |
| `RA_RECHECK` | 마케팅 작성자가 확인한 대안 문구 | 최신 보고서의 실행 ID와 보고서 | `null` | `null` | 확인한 문구를 다시 나눠 검색 후 판정한다. |

[Supervisor 입출력 JSON 예시](../data/agent_contract/supervisor_io_examples.json)의 `backendJobs`에 세 단계의 전체 요청 본문이 있다. 순서는 최초 심의 `run_example_001`, 첫 대안 문구 생성 이후 재심의 `run_example_003`, 재심의 결과에 법무 의견이 도착한 뒤 다시 요청한 대안 문구 생성 `run_example_004`다. 마지막 예시의 `text`에는 원문이, `baseReport.reviewedText`에는 재심의 문구가 들어가므로 둘을 구분한다. 예시의 첨부 URL은 테스트 주소다. 첨부 내려받기까지 검증할 때는 테스트 백엔드가 발급한 서명 URL을 사용한다.

## 검색 인터페이스

### 개별인정형 원료의 제품 사실 조회

평가 입력에 확인된 `recognitionNo`가 있으면 `product.identifiers.recognitionNo`로 보내고 `PRODUCT_FACT`를 검색 대상에 추가한다. 조회 시 번호 전체가 `YYYY-N` 형식(예: `제2023-040호` → `2023-40`)으로 해석되는 경우만 사용한다. 번호가 없거나 형식이 틀리거나 자료에 없으면 `productFacts=[]`로 두며 제품 사실을 추측하지 않는다. 현재 백엔드 요청에는 이 필드가 없으므로 구조화 평가 입력에서 먼저 사용한다. 실서비스에서 제품과 인정번호의 연결은 백엔드가 확인해 전달해야 한다.

개별인정형 정보·기능성 원료인정현황의 원문 레코드에서 확인한 기능성만 `PRODUCT_FACT`로 반환한다. 동일 문구는 근거 하나에 출처 목록을 묶고, 다른 문구는 출처 청크별로 안정적인 `fact:<chunkId>`를 부여한다. 같은 번호가 서로 다른 원료명을 가리키면 자동 근거에서 제외한다. 괄호·꺾쇠 속 보조 표기(영문명·인정번호·상표), 띄어쓰기·기호만 다르거나, 한쪽 이름이 다른 쪽을 포함하거나, 글자가 거의 같은(펩타이드/펩티드) 이름은 같은 원료로 본다(2026-12-02 기준 749개 번호 중 8개 제외. 대부분 2007년 구·New 계열 번호가 겹친 것이고, 그린마테·오가피·인삼 3개는 같은 원료일 수 있으나 보수적으로 제외). 색인할 레코드 파일이나 원본 문서가 없는 환경에서는 `NO_MATCH`로 숨기지 않고 `PRODUCT_FACT` 대상을 `FAILED`(`SOURCE_NOT_FOUND`)로 보고한다. 고시형 원료명 매핑은 이 조회의 범위 밖이다. 골든셋·평가 경로에 `recognitionNo`를 넣는 작업은 데이터 담당이 진행한다.

논리 함수 시그니처는 `search_evidence(request: SearchRequest) -> SearchResult`다. Supervisor는 `AI_SCREENING`과 `RA_RECHECK`의 대상 문장별로 호출한다. `RA_SUGGEST`는 직전 보고서와 법무 의견을 사용해 추천 문구를 생성한다.

| 검색 경로 | 조회 대상 |
| --- | --- |
| `VECTOR` | 광고 문장과 의미가 비슷한 법령 조항·고시·위반 사례의 텍스트 청크를 찾는다. |
| `GRAPH` | 제품·원료·인정된 기능성·허용 문구·위반 유형·법령 사이의 확인된 관계를 탐색하고, 그 관계를 뒷받침하는 원문 청크를 함께 찾는다. |
| `HYBRID` | 유사한 문구와 제품·원료의 적용 관계가 모두 필요할 때 두 경로를 호출해 하나의 근거 후보 배열로 합친다. |

예를 들어 질병 치료를 주장하는 광고와 유사한 법령·사례를 찾을 때는 `VECTOR`를 사용한다. 특정 원료의 인정 기능성과 해당 제품에 적용되는 허용 문구를 확인할 때는 `GRAPH`를 사용한다. [Neo4j 규정 그래프](Neo4j_그래프_스키마_설계서v1.1.md#4-규정-그래프)

| 요청 필드 | 값 |
| --- | --- |
| `stage`, `sentenceId` | 실행 단계와 해당 광고 내 문장 ID. 재심의는 확인한 추천 문구를 다시 분리해 ID를 부여한다. |
| `text`, `context` | 대상 문장과 판단에 필요한 주변 문맥. 문맥이 없으면 빈 문자열을 쓴다. |
| `productCategory`, `productFacts` | 백엔드 제품 분류와 확인된 제품·증빙 사실 배열. 확인된 사실이 없으면 `[]`. |
| `asOfDate` | 검색 정책의 기준 날짜 `YYYY-MM-DD`. 시행 전 고시 포함 여부는 반환된 `policyVersion`의 규칙을 따른다. |
| `searchTargets` | 검색할 대상 배열. 각 대상은 `LEGAL_PROVISION`, `ALLOWED_PHRASE`, `PRODUCT_FACT`, `REFERENCE_CASE` 중 하나다. |
| `mode`, `topK` | Supervisor가 선택한 `VECTOR`, `GRAPH`, `HYBRID` 중 하나와 최종 후보 수 상한. 최초 실험 제안은 문장당 5개다. |

| 응답 필드 | 값 |
| --- | --- |
| `sentenceId` | 요청에서 받은 값. 판정 입력을 조립할 때 같은 문장인지 확인한다. |
| `status` | `OK`는 후보 1개 이상, `EMPTY`는 검색 성공 후 적격 후보 0개, `FAILED`는 필수 검색 경로의 오류·타임아웃이다. |
| `targetStatuses` | 요청의 `searchTargets` 각각을 키로 사용하는 상태 객체. `FOUND`는 검색을 완료하고 후보를 찾음, `NO_MATCH`는 검색을 완료했지만 후보가 없음, `FAILED`는 해당 대상의 검색을 완료할 수 없음을 뜻한다. |
| `evidence` | 출처 검증, 중복 제거, 정렬까지 끝난 후보 배열. 모델에 전달하는 순서 그대로 기록한다. `EMPTY`·`FAILED`이면 `[]`. |
| `corpusVersion`, `indexVersion`, `policyVersion` | 각각 원문 데이터 릴리스, 검색 인덱스·설정 릴리스, 적용 규칙 버전이다. `HYBRID`의 `indexVersion`은 벡터와 그래프 버전을 함께 추적할 수 있어야 한다. 실제 검색의 `OK`·`EMPTY`에서는 모두 채운다. 실패로 확인할 수 없는 버전은 `null`. |
| `failedModes` | 실패한 실제 경로 목록. 원소는 `VECTOR` 또는 `GRAPH`. 성공과 빈 결과는 `[]`. |

`HYBRID`는 두 경로의 후보를 정규화한 뒤 같은 `id`를 합치고 `matchedBy`에 양쪽 경로를 기록한다. 경로별 원시 점수는 각 경로 안에서 사용하고, 최종 순위는 합의한 랭킹 규칙으로 정한다. 동률은 `id` 오름차순으로 고정한다. 첫 버전에서 `HYBRID`의 두 경로는 모두 필수다. 요청 경로가 실패하면 `FAILED`로 반환하고, Agent는 기존 `SEARCH_FAILED` 계약을 사용한다.

`EMPTY`는 검색을 실행했지만 적격 후보를 얻지 못했다는 뜻이다. 기능성·예외 판단처럼 근거가 필요한 문장은 보완 검색을 먼저 하고, 끝까지 근거가 없으면 성공 보고서 생성을 중단하고 `NO_EVIDENCE`(`retryable=false`)로 실패를 통지한다. [실패 코드](백엔드_검토흐름_Agent연동.md#실패-코드) 단순 식감처럼 근거 조회가 필요 없는 사례는 가이드의 판정 기준에 따라 빈 배열을 입력할 수 있다. [판정 모델 입력과 실패 처리](../src/model/파인튜닝_구현_가이드.md#4-모델-입력과-정답-형식을-고정한다)

검색기 응답의 `targetStatuses`는 Agent와 고정 근거 파일에 그대로 전달한다. 필수 법령 검색이 `NO_MATCH`이면 보완 검색을 검토하고, `FAILED`이면 실패한 검색 경로와 사유를 확인한다. 참고 사례가 반환돼도 필수 법령 검색 상태는 별도로 확인한다.

### Supervisor 검증용 고정 응답

[Supervisor 입출력 JSON 예시](../data/agent_contract/supervisor_io_examples.json)의 `search.request`는 최초 심의의 첫 문장을 검색할 때 보내는 요청이다. 검색기를 대체하는 테스트에서는 같은 요청에 `search.responses`에서 케이스 하나를 골라 반환한다. 각 응답은 실제로 Supervisor가 읽는 `SearchResult`와 같은 구조다.

| JSON 키 | Supervisor가 받는 값 | 확인할 동작 |
| --- | --- | --- |
| `search.responses.OK` | `status: "OK"`, `targetStatuses.LEGAL_PROVISION: "FOUND"`, 법령 근거 1건 | `sentenceId`를 확인하고 근거를 판정 입력으로 전달한다. |
| `search.responses.EMPTY` | `status: "EMPTY"`, `targetStatuses.LEGAL_PROVISION: "NO_MATCH"`, `evidence: []` | 검색은 성공했다. 근거가 필요한 문장에서는 보완 검색으로 분기한다. |
| `search.responses.FAILED` | `status: "FAILED"`, `targetStatuses.LEGAL_PROVISION: "FAILED"`, `failedModes: ["GRAPH"]` | 필수 그래프 검색이 실패했다. 판정을 중단하고 백엔드에 `SEARCH_FAILED`를 통지한다. |

## 근거 항목

| 필드 | 값 |
| --- | --- |
| `id`, `kind` | 정규화한 근거 ID와 `LAW`(법령·고시), `CASE`(사례), `FACT`(제품·원료·인정 정보) 중 하나. 첫 버전은 유형별 청크당 하나로 정리하고 `<kind>:<sourceChunkId>`를 사용한다. 근거를 저장·조회할 때는 `corpusVersion`과 `id`를 함께 사용해 같은 청크 ID를 재사용한 개정본을 구분한다. |
| `title`, `reference`, `excerpt` | 출처명, 조항 또는 원문 위치, 모델이 읽는 발췌. 적용 조건과 예외가 결론에 필요하면 함께 보존한다. |
| `quoteStartOffset`, `quoteEndOffset` | 검색기 `results[]`에 있는 인용 구절의 청크 내 위치다. `chunkId`로 조회한 청크 원문의 유니코드 코드 포인트를 0부터 세고, 끝 오프셋에 있는 문자는 범위에서 제외한다. 시작과 끝을 함께 확인할 수 없으면 둘 다 `null`로 보낸다. |
| `conditions`, `allowedCodes` | 적용 조건 배열과 근거에 연결된 백엔드 허용 코드 배열. `allowedCodes`는 `LAW`만 채운다. 연결된 값이 없으면 `[]`. |
| `url`, `noticeNo`, `effectiveDate`, `caseDate` | 원문 URL과 발령번호·시행일·사례일. 해당 값이 없으면 `null`. |
| `source` | `documentId`, `sourceChunkId`, `sourcePage`, `sourceSpan`, `documentVersion`. 처음 네 필드는 청킹의 `document_id`, `source_chunk_id`, `source_page`, `source_span`에서 매핑한다. `documentVersion`은 문서 레지스트리의 `version`이다. 페이지·범위·문서 버전이 없으면 `null`을 사용한다. GraphRAG는 `Evidence.source_chunk_id`로 원문을 역참조한다. |
| `matchedBy` | 이 후보를 반환한 경로. `VECTOR`·`GRAPH`를 중복 없이 기록하고, 사람 검수 근거에는 `[]`를 사용한다. |

검증을 통과한 출처만 반환한다. 그래프의 `CANDIDATE`·`UNVERIFIED` 관계는 판정 근거에서 제외한다. Agent는 판정의 `evidenceIds`·`caseIds`를 이번 요청의 후보에서 검증한다. 부적합 결과에는 선택한 위반 코드와 연결된 `LAW` 근거가 필요하다. 해당 근거의 `title`, `reference`, `url`, `noticeNo`, `effectiveDate`와 같은 버전의 `lawText`로 `findings[].sources`를 조립한다. `CASE` 후보의 `excerpt`는 `referenceCases[].summary`, `reference`는 `caseRef`로 옮긴다. [Neo4j 근거 구조](Neo4j_그래프_스키마_설계서v1.1.md#33-evidence-관련-엣지) · [백엔드 보고서 검증](백엔드_검토흐름_Agent연동.md#6-완료-통지-검증-규칙)

Agent는 검증된 후보의 `id`를 `sources[].evidenceId`로, `source.sourceChunkId`를 `sources[].chunkId`로 옮긴다. `source`의 `documentId`, `sourcePage`, `sourceSpan`, `documentVersion`은 같은 이름의 보고서 필드에 복사한다. `documentVersion`은 인용한 문서의 버전이며, 검색용 원문 묶음의 버전은 `corpusVersion`에 기록한다.

Agent가 검색기 `results[]`를 `evidence[]`로 변환할 때 원문 청크의 `[quoteStartOffset, quoteEndOffset)` 부분이 응답의 `quote`와 정확히 같은지 확인한다. 두 오프셋이 있으면 고정 근거의 `excerpt`에도 검사한 `quote`를 담아 재실행 시 같은 위치를 확인할 수 있게 한다.

## 고정 근거 JSONL

UTF-8 JSONL에 문장당 한 줄을 저장한다. 레코드는 `schemaVersion`, `snapshotId`, `sampleId`, `origin`, `capturedAt`, `request`, `result`로 구성한다. `schemaVersion`은 이 파일 형식의 버전이고, `capturedAt`은 시간대가 있는 ISO 8601 시각이다. 아래는 실제 검색 결과를 고정할 때의 형식을 보여주는 테스트 예시다. 제품·근거 ID·버전·발췌는 형식 확인용 값이다.

```json
{
  "schemaVersion": "0.1",
  "snapshotId": "validation-retrieved-v1",
  "sampleId": "ad-example-001-s1",
  "origin": "RETRIEVED",
  "capturedAt": "2026-12-01T10:00:00+09:00",
  "request": {
    "stage": "AI_SCREENING",
    "sentenceId": "s1",
    "text": "이 과자는 당뇨병을 치료합니다.",
    "context": "",
    "productCategory": "GENERAL_FOOD",
    "productFacts": ["포장 판매되는 일반 과자"],
    "asOfDate": "2026-12-01",
    "mode": "HYBRID",
    "searchTargets": ["LEGAL_PROVISION"],
    "topK": 5
  },
  "result": {
    "sentenceId": "s1",
    "status": "OK",
    "targetStatuses": {"LEGAL_PROVISION": "FOUND"},
    "corpusVersion": "example-corpus-v1",
    "indexVersion": "example-hybrid-v1",
    "policyVersion": "example-policy-v1",
    "failedModes": [],
    "evidence": [
      {
        "id": "LAW:example-decree-appendix-1-b",
        "kind": "LAW",
        "title": "식품 등의 표시·광고에 관한 법률 시행령",
        "reference": "제3조 제1항, 별표 1 제1호 나목",
        "excerpt": "질병 치료 효과가 있다고 표현하는 광고에 관한 기준",
        "quoteStartOffset": null,
        "quoteEndOffset": null,
        "conditions": [],
        "allowedCodes": ["1-나"],
        "url": null,
        "noticeNo": null,
        "effectiveDate": null,
        "caseDate": null,
        "source": {
          "documentId": "example-decree",
          "sourceChunkId": "example-decree-appendix-1-b",
          "sourcePage": null,
          "sourceSpan": "별표 1 제1호 나목",
          "documentVersion": "example-decree-v1"
        },
        "matchedBy": ["VECTOR", "GRAPH"]
      }
    ]
  }
}
```

1. **실제 검색 고정.** `origin=RETRIEVED`로 기록한다. 정답 근거가 검색에 빠져도 실제 반환된 후보와 순서를 보존한다. 보완 검색이 있었다면 마지막으로 판정에 사용할 후보 묶음을 고정한다. `FAILED`는 검색 실패 통계에, `EMPTY`는 빈 결과 통계에 남긴다.
2. **검수 근거 고정.** `origin=ORACLE`과 별도 `snapshotId`를 사용한다. 비교할 실제 검색 표본과 `sampleId`, 광고 입력, `corpusVersion`, `policyVersion`을 맞춘다. `indexVersion`은 `null`, `failedModes`와 `matchedBy`는 `[]`로 쓴다. 검수자가 확정한 근거 ID는 같은 원문 청크에 같은 ID를 부여한다.
3. **판정 평가용으로 변환.** `sampleId`로 검수 라벨을 연결한다. 요청의 `sentenceId`, `text`, `context`, `productCategory`, `asOfDate`, `productFacts`와 순서가 고정된 후보의 `id`, `kind`, `reference`, `excerpt`, `conditions`, `allowedCodes`를 모델 프롬프트에 담는다. 정답은 가이드의 `completion`에 둔다. 오프라인 평가에서는 `EMPTY`를 빈 근거 배열로 유지한다. `FAILED`는 검색 실패로 집계하고 RunPod에 전달한 표본 수와 전체 검색 표본 수를 함께 보고한다.
4. **동일 비교 입력 확인.** 고정 근거 JSONL과 변환한 평가 JSONL의 SHA-256을 실험 기록에 남긴다. Baseline과 LoRA는 같은 평가 파일을 읽는다. 원문·후보·순서·정책을 바꾸면 새 `snapshotId`를 쓴다. [RunPod 평가 데이터 형식](../src/model/파인튜닝_구현_가이드.md#101-올릴-파일과-채점-기준-준비)

## 첫 연결 검증과 담당 범위

| 확인할 케이스 | 기대 결과 |
| --- | --- |
| 벡터와 그래프가 같은 출처를 반환 | 동일 원문 버전의 근거 ID 하나와 양쪽 `matchedBy`가 남는다. |
| 검색은 성공했지만 적격 후보 없음 | `EMPTY`와 `evidence: []`. Agent는 근거가 필요한 문장을 보완 검색으로 보낸다. |
| 벡터 성공, 필수 그래프 경로 타임아웃 | `FAILED`, `failedModes: ["GRAPH"]`를 남기고 Agent가 `SEARCH_FAILED`를 처리한다. |
| 사람 정답 근거가 실제 후보에 없음 | 실제 검색 후보를 그대로 저장하고, 검수 근거 조건에서만 해당 ID를 제공한다. |
| Baseline과 LoRA 재평가 | 같은 `sampleId` 순서, 후보 ID·본문·순서, 평가 파일 해시가 나온다. |

Supervisor 구현 전에는 여섯 JSON 예시로 단계 분기와 검색 상태 처리를 대조한다. 주 담당과는 후보 수를, 검색·온톨로지 담당과는 실제 원문 ID와 인덱스 버전값을 확인한다.
