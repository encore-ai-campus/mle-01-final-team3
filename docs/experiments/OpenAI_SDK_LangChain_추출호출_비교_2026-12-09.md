# OpenAI SDK와 LangChain 추출 호출 비교 (2026-12-09)

서술형 텍스트에서 개체와 관계(S-P-O)를 추출하는 LLM 호출부를 비교했다. 기존 `chat.completions.create` + `LLMExtraction.model_validate_json`을 `ChatPromptTemplate → ChatOpenAI → PydanticOutputParser`로 바꿨다. JSON 모드와 Pydantic 출력 스키마는 유지했고, Neo4j Driver 적재 경로는 변경하지 않았다. 현재 구현은 `ChatOpenAI.with_structured_output(LLMExtraction)`이 아니다.

모의 HTTP 응답, 합성 예문 실 API 호출, 검수 승인 표본 실 API 호출은 **서로 다른 실험**이다. 합성 예문의 만점이나 두 경로의 시간 차이를 운영 성능이 좋아졌다는 근거로 쓰지 않는다. 실제 API 표본에서는 같은 입력·모델·프롬프트·`temperature=0`에서도 일부 출력이 달랐다.

실제 호출에서는 LangChain 요청에 `stream: false`가 추가된 차이도 있었다. 이 차이를 성능 개선의 근거로 사용하지 않는다.

전환 커밋은 `31029a0`이다. 회귀 테스트 `uv run pytest tests/test_llm_chain.py -q`는 당시 모의 응답 4건을 통과했다. 구현 근거: [`llm_ner_re.py`](../../src/data_extraction/llm_ner_re.py), [`llm_chain.py`](../../src/data_extraction/llm_chain.py), [`extraction_loader.py`](../../src/graph_loading/extraction_loader.py), [`test_llm_chain.py`](../../tests/test_llm_chain.py).

발표용 요약: 서술형 텍스트의 개체·관계 추출 호출을 LangChain 체인으로 전환했다. 출력은 기존 Pydantic 스키마로 검증하고, 검증된 결과는 Neo4j Driver로 적재한다. 아래 측정은 호출 경로별 결과이며 일반적인 속도·비용·추출 정확도 우열을 입증하지 않는다.

## 1. 고정 응답 비교

과거 구현의 `chat.completions.create` + `LLMExtraction.model_validate_json`과 현재 구현의 `ChatPromptTemplate → ChatOpenAI → PydanticOutputParser`를 비교했다. 두 경로는 같은 `SYSTEM_PROMPT`, `build_user_prompt`, JSON 모드, `temperature=0`, Pydantic 출력 스키마를 사용했다. 입력은 짧은 공개 예시 문장 2개이며, 호출 순서를 번갈아 실행했다. Neo4j 적재나 검색 성능 비교가 아니다.

재현 명령: `.venv/Scripts/python.exe scripts/benchmark_langchain_extraction.py --mode mock --repeats 100`.

| 지표 | 직접 SDK | LangChain |
|---|---:|---:|
| 고정 HTTP 응답 처리 | 200/200 성공 | 200/200 성공 |
| Pydantic 스키마 통과 | 200/200 | 200/200 |
| 지연시간 중앙값 | 2.6 ms | 6.8 ms |
| 지연시간 p95 | 7.9 ms | 18.0 ms |
| 원문에 실제 포함된 비어 있지 않은 인용 | 200/200 | 200/200 |

동일 입력 쌍의 파싱 결과 해시는 **200/200 일치**했다. 원본 측정 파일은 [`langchain_sdk_mock_2026-12-09.json`](langchain_sdk_mock_2026-12-09.json), SHA-256 `75F5C98B6FC1D459DB36E3AFFB4277EAF6A0D23E220F655C68DB2871C2C9150E`이다. 파일의 토큰 100/30은 모의 서버가 돌려준 **가짜 값**이므로 비용 또는 실제 모델 토큰 지표로 해석하지 않는다.

이 실험은 네트워크와 모델 추론을 제거한 **클라이언트 처리 시간** 비교다. 수 ms 차이를 실서비스 응답 시간이나 LLM 추출 정확도 개선으로 주장할 수 없다. 정답 라벨이 없으므로 환각률도 측정하지 않았다. 코드로는 고정 응답의 인용 문자열이 입력 문장에 들어 있는지만 확인했다.

### 초기 실 API 실행 상태

첫 `--mode live --repeats 3` 시도는 직접 SDK 6회와 LangChain 6회가 각각 `AuthenticationError` / `OpenAIAuthenticationError`로 실패했다. [실패 기록](langchain_sdk_live_2026-12-09.json)은 당시 키의 상태만 나타낸다. 키 교체 후 실호출 결과는 아래 2절과 3절에 있다.

## 2. 합성 예문 실 API 비교

### 범위와 실행

새 API 키로 `gpt-4o-mini`를 호출했다. 두 경로 모두 같은 시스템·사용자 프롬프트, `temperature=0`, JSON 모드, `LLMExtraction` Pydantic 스키마, 재시도 0회를 사용했다. 여섯 개의 **새로 작성한 합성 예문**을 각 경로에서 두 번 실행했다(경로별 12회, 총 24회). 매 반복에서 경로 호출 순서를 바꿨다. 문장과 기대 개체·관계는 [`benchmark_langchain_extraction.py`](../../scripts/benchmark_langchain_extraction.py)의 `SYNTHETIC_GOLD`에 고정돼 있다.

실행 명령: `.venv/Scripts/python.exe scripts/benchmark_langchain_extraction.py --mode live --dataset synthetic-gold --repeats 2`.

원본: [`langchain_sdk_live_synthetic_2026-12-09.json`](langchain_sdk_live_synthetic_2026-12-09.json), SHA-256 `D7FB14C500AEFC91A02DBF6DFDEE9916A7A89B4A05E0FA3DFD1CB5699F4AAD55`. 요청·응답 전문과 API 키는 저장하지 않았다. 원본에는 표본 ID, 호출 순서, 시간, API가 보고한 토큰 수, 파싱 결과 해시, 기대 라벨과의 일치 건수가 있다.

| 지표 | 직접 OpenAI SDK | LangChain LCEL |
|---|---:|---:|
| 실제 API 호출 / 스키마 통과 | 12/12 | 12/12 |
| 응답 시간 중앙값 | 1.5118초 | 1.4467초 |
| 응답 시간 p95 (저장된 계산 방식) | 2.1986초 | 2.2699초 |
| 입력 토큰 | 14,832 | 14,832 |
| 출력 토큰 | 1,014 | 1,014 |
| 개체 정밀도·재현율·F1 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| 관계 정밀도·재현율·F1 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| 비어 있지 않은 원문 인용 중 입력에 포함된 인용 | 22/22 | 22/22 |

같은 표본·반복 번호의 파싱 결과 해시는 **12/12쌍 일치**했다. 개체 점수의 분모는 경로별 정답 개체 16개, 관계 점수의 분모는 경로별 정답 관계 6개다. 두 반복을 합쳐 계산한 수치이므로 독립 표본은 6문장이다. 출력 해시는 이번 호출 쌍에서만 일치를 확인했으므로, `temperature=0`이면 항상 같은 답이 나온다고 볼 수는 없다.

### 토큰 비용 추정

[OpenAI의 `gpt-4o-mini` 모델 페이지](https://developers.openai.com/api/docs/models/gpt-4o-mini)는 일반 입력 $0.15/100만 토큰, 캐시 입력 $0.075/100만 토큰, 출력 $0.60/100만 토큰으로 표시한다(2026-12-09 확인). 캐시 입력 토큰을 별도로 저장하지 않았으므로 **모든 입력을 일반 단가로 계산한 추정 상한**은 경로별 `14,832 × $0.15/1,000,000 + 1,014 × $0.60/1,000,000 = $0.0028332`이다. 두 경로의 추정 상한은 같다. 이 값은 API 청구 내역이 아니다.

### 해석과 제한

- 중앙값은 LangChain이 0.0651초 짧고 p95는 0.0713초 길다. 경로별 12회이며 네트워크·서버 변동을 분리하지 않았으므로 **속도 우열은 입증되지 않았다**.
- 두 경로의 토큰 수와 단순 합성 예문 라벨 대비 점수는 같다. LangChain 전환으로 모델 추출 정확도가 개선됐다고 주장할 수 없다.
- `22/22`는 인용 문자열의 **원문 부분문자열 일치** 검사다. 의미적 환각이나 법률 해석의 정확도를 검증한 지표가 아니다.
- 저장소의 검수 승인 `llm_nerre` 9건은 **이 합성 예문 실행**에 사용하지 않았다. 이후 사용자가 해당 표본의 외부 전송을 명시적으로 승인했고, 아래 3절의 승인 표본 비교를 실행했다. 이 문서의 1.000 점수는 합성 예문에만 적용된다.

## 3. 검수 승인 표본 실 API 비교

### 목적과 조건

사용자가 저장소의 검수 승인 자유 텍스트 9건을 외부 API로 보내는 것을 명시적으로 승인한 뒤 실행했다. 대상은 [`extraction_gold_v1.jsonl`](../../data/data_extraction/extraction_gold_v1.jsonl)의 `route=llm_nerre`, `reviewStatus=APPROVED` 9건이다. 원본 파일 SHA-256은 `0d85b4ee2508841a088e9bdd54ab3e963a411b8481ad9be6ae0ba269ea8673bb`이다. **원문 텍스트만** 모델 입력에 넣었고 정답 라벨은 로컬 채점에만 사용했다.

두 경로는 같은 `gpt-4o-mini`, 시스템·사용자 프롬프트, JSON 모드, `temperature=0`, Pydantic 출력 스키마, 재시도 0회를 사용했다. 각 표본을 각 경로에서 두 번 호출했고, 반복 회차마다 호출 순서를 교대했다. 총 36회다. 실행 명령:

```powershell
.venv/Scripts/python.exe scripts/benchmark_langchain_extraction.py --mode live --dataset gold-llm --repeats 2
```

결과 원본: [`langchain_sdk_live_gold_2026-12-09.json`](langchain_sdk_live_gold_2026-12-09.json), SHA-256 `E5AA9315DE966E51589634A6086C83FA134736080CB2E32A8AE8D876EF193ABF`. 원본에는 호출별 시간·토큰 수·개체/관계 일치 건수·파싱 결과 해시만 저장했다. 원문, 모델 응답 전문, API 키는 저장하지 않았다.

### 실측 결과

| 지표 | 직접 OpenAI SDK | LangChain LCEL |
|---|---:|---:|
| 실제 호출 / 스키마 통과 | 18/18 | 18/18 |
| 응답 시간 중앙값 | 1.3680초 | 1.2228초 |
| 응답 시간 p95 (실행기 계산 방식) | 4.2047초 | 3.5306초 |
| 입력 토큰 | 23,646 | 23,646 |
| 출력 토큰 | 1,860 | 1,493 |
| 개체 TP / 예측 / 정답 | 17 / 24 / 20 | 18 / 22 / 20 |
| 개체 정밀도 / 재현율 / F1 | 0.708 / 0.850 / 0.773 | 0.818 / 0.900 / 0.857 |
| 관계 TP / 예측 / 정답 | 2 / 9 / 4 | 0 / 6 / 4 |
| 관계 정밀도 / 재현율 / F1 | 0.222 / 0.500 / 0.308 | 0 / 0 / 0 |
| 비어 있지 않은 인용 중 입력에 그대로 포함된 것 | 30/33 | 24/28 |

같은 표본·반복 번호의 파싱 결과 해시는 **14/18쌍 일치**했다. 다른 4쌍은 E0022, E0024, E0029에서 발생했다. 같은 프롬프트와 모델에 `temperature=0`을 줬어도 출력이 달라질 수 있음을 이번 측정에서도 확인했다.

### 비용 추정

[OpenAI 모델 페이지](https://developers.openai.com/api/docs/models/gpt-4o-mini)의 `gpt-4o-mini` 일반 입력 $0.15/100만 토큰, 출력 $0.60/100만 토큰을 적용했다(2026-12-09 확인). 캐시 입력 토큰을 별도로 기록하지 않았으므로 전부 일반 입력 단가로 계산한 **추정 상한**이다.

| 경로 | 계산 | 추정 상한 |
|---|---|---:|
| 직접 SDK | 23,646 × $0.15/1,000,000 + 1,860 × $0.60/1,000,000 | $0.0046629 |
| LangChain | 23,646 × $0.15/1,000,000 + 1,493 × $0.60/1,000,000 | $0.0044427 |

차이 $0.0002202는 이 실행의 **출력 토큰 차이**에서 왔다. API 청구 내역을 조회한 값이 아니며, 프레임워크가 일반적으로 토큰 비용을 줄인다는 근거가 아니다.

### 해석 한계

- 점수는 **원시 LLM JSON 출력**을 승인 라벨과 대조한 것이다. 운영 추출 경로의 규칙 기반 인용 구조화, 개체 병합, 근거 인용 필터와 Neo4j 적재를 포함하지 않는다. 기존 보고서의 파이프라인 최종 정확도와 직접 비교하지 않는다.
- 독립 표본은 9청크다. 두 번 반복해 분모가 개체 20, 관계 4로 보이지만, **고유 정답은 개체 10개·관계 2개**뿐이다. 특히 관계 점수의 경로별 차이는 E0024 한 청크의 출력 변동에 크게 좌우된다.
- 승인 표본은 과거 오류 분석과 수정에 사용된 **개발 표본**이다. 홀드아웃 일반화 성능이 아니며, 이 결과만으로 LangChain이 개체 추출에서 우수하거나 관계 추출에서 열등하다고 결론 내릴 수 없다.
- `30/33`, `24/28`은 원시 출력의 인용 문자열이 입력 문장에 그대로 있는지 본 수치다. 의미적 환각률이나 법률 판단 정확도가 아니다. 운영 파이프라인은 인용 검사를 추가로 수행한다.
- 응답 시간에는 네트워크와 모델 추론이 포함된다. 경로별 18회에서 LangChain의 중앙값과 p95가 낮았지만, 서버 변동과 출력 길이의 영향을 분리하지 않았다. **속도 우열도 확정할 수 없다.**


## 원본 전문 보존

아래는 통합 전 문서의 전문이다. 당시 기록과 현재 기준이 다를 수 있으므로 위 본문을 현재 안내로 사용한다. 원본 문구를 코드 블록으로 실었으며 줄 끝 공백만 정리했다.

<details>
<summary>LangChain_전환_성능표.md · Git 원본 SHA-256 588dbb3bf5d30065976ffa22e069a39715b95dee1f538aafdc5ffa0864debe28</summary>

~~~~~markdown
# LangChain 전환 전후 비교 — S-P-O 추출·적재

발표용 요약. 비교 대상은 서술형 텍스트에서 개체와 관계(S-P-O)를 추출하는 LLM 호출부다. Neo4j 적재 경로는 변경하지 않았다.

## 전환 전후 비교표

| 지표 | 전환 전: OpenAI SDK | 전환 후: LangChain | 판단 |
|---|---|---|---|
| LLM 호출 방식 | `chat.completions.create` 직접 호출 | `ChatPromptTemplate → ChatOpenAI → PydanticOutputParser` 체인 | 호출 구성 변경 |
| 모델 설정 | `temperature=0`, JSON 모드 | `temperature=0`, JSON 모드 | 설정 유지 |
| 출력 스키마 | `LLMExtraction.model_validate_json` | `PydanticOutputParser(LLMExtraction)` | 같은 Pydantic 모델로 검증 |
| 추출 결과 구조 | 개체 `entities`, 관계 `relationships` | 개체 `entities`, 관계 `relationships` | 구조 유지 |
| API 요청의 스트리밍 | 별도 설정 없음 | 실제 호출에서 `stream: false` 추가 관찰 | 요청 인자 차이. 성능 개선 근거는 아님 |
| 동일 응답에 대한 동작 | 전환 전 코드에서 Pydantic 검증 | 전환 후 모의 응답 테스트 통과 | 전후 실호출 결과의 완전 일치 측정은 없음 |
| 응답 시간·처리량 | 전후 비교 측정값 없음 | 전후 비교 측정값 없음 | 속도 우열 판단 불가 |
| 토큰 사용량·비용 | 전후 비교 측정값 없음 | 전후 비교 측정값 없음 | 비용 우열 판단 불가 |
| 그래프 적재 | Neo4j Driver | Neo4j Driver | 적재 방식 유지 |

## 발표 때 쓸 문장

> 서술형 텍스트의 개체·관계(S-P-O) 추출 호출을 LangChain 체인으로 전환했습니다. 출력은 기존 Pydantic 스키마로 검증하고, 검증된 결과는 Neo4j Driver로 적재합니다.

실제 LLM 호출에서 결과 차이가 관찰되었지만, 모델 실행의 변동이 있어 그 차이를 LangChain 전환 효과로 해석하지 않는다. `temperature=0`도 응답의 완전한 재현성을 보장하지 않는다.

## 확인 범위와 출처

- 현재 구현은 `ChatOpenAI.with_structured_output(LLMExtraction)`이 **아니다**. JSON 모드의 `ChatOpenAI` 뒤에 `PydanticOutputParser`를 연결한 LCEL 체인이다. 발표 문구도 현재 구현을 기준으로 썼다.
- 전환 커밋: `31029a0` (`feat: OpenAI SDK와 JSON 모드를 쓰고 Pydantic으로 검증하던걸 LangChain으로 대체`). 전후 구현은 이 커밋과 직전 버전으로 확인했다.
- 전환 후 회귀 테스트: `uv run pytest tests/test_llm_chain.py -q` → **4 passed**. 모의 LLM 응답으로 프롬프트, 추출, 유효하지 않은 JSON의 실패 처리, 검증 응답을 확인한다. 실 API의 전후 성능 시험은 아니다.
- 코드 근거: [`llm_ner_re.py`](../src/data_extraction/llm_ner_re.py), [`llm_chain.py`](../src/data_extraction/llm_chain.py), [`extraction_loader.py`](../src/graph_loading/extraction_loader.py), [`test_llm_chain.py`](../tests/test_llm_chain.py).
- 기존 [지식 추출·그래프 품질 수치](./중간발표_지식추출_그래프품질_요약.md)는 여러 추출 로직의 수정 전후 평가다. **LangChain 전환 전후의 성능 수치로 사용하지 않는다.**

실제 속도 비교가 필요하면 같은 입력·모델·프롬프트·동시성에서 두 구현을 반복 실행하고, 응답 시간 중앙값과 p95, 토큰 사용량, 스키마 통과율, S-P-O 일치율을 별도로 기록해야 한다.
~~~~~

</details>

<details>
<summary>experiments/langchain_sdk_live_synthetic_comparison_2026-12-09.md · Git 원본 SHA-256 d36758e61fac00585cac8b2709ece4c5e377203b85cfa886a07008fc52544389</summary>

~~~~~markdown
# 직접 SDK와 LangChain 실제 API 호출 비교 (2026-12-09)

## 범위와 실행

새 API 키로 `gpt-4o-mini`를 호출했다. 두 경로 모두 같은 시스템·사용자 프롬프트, `temperature=0`, JSON 모드, `LLMExtraction` Pydantic 스키마, 재시도 0회를 사용했다. 여섯 개의 **새로 작성한 합성 예문**을 각 경로에서 두 번 실행했다(경로별 12회, 총 24회). 매 반복에서 경로 호출 순서를 바꿨다. 문장과 기대 개체·관계는 [`benchmark_langchain_extraction.py`](../../scripts/benchmark_langchain_extraction.py)의 `SYNTHETIC_GOLD`에 고정돼 있다.

실행 명령: `.venv/Scripts/python.exe scripts/benchmark_langchain_extraction.py --mode live --dataset synthetic-gold --repeats 2`.

원본: [`langchain_sdk_live_synthetic_2026-12-09.json`](langchain_sdk_live_synthetic_2026-12-09.json), SHA-256 `D7FB14C500AEFC91A02DBF6DFDEE9916A7A89B4A05E0FA3DFD1CB5699F4AAD55`. 요청·응답 전문과 API 키는 저장하지 않았다. 원본에는 표본 ID, 호출 순서, 시간, API가 보고한 토큰 수, 파싱 결과 해시, 기대 라벨과의 일치 건수가 있다.

| 지표 | 직접 OpenAI SDK | LangChain LCEL |
|---|---:|---:|
| 실제 API 호출 / 스키마 통과 | 12/12 | 12/12 |
| 응답 시간 중앙값 | 1.5118초 | 1.4467초 |
| 응답 시간 p95 (저장된 계산 방식) | 2.1986초 | 2.2699초 |
| 입력 토큰 | 14,832 | 14,832 |
| 출력 토큰 | 1,014 | 1,014 |
| 개체 정밀도·재현율·F1 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| 관계 정밀도·재현율·F1 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| 비어 있지 않은 원문 인용 중 입력에 포함된 인용 | 22/22 | 22/22 |

같은 표본·반복 번호의 파싱 결과 해시는 **12/12쌍 일치**했다. 개체 점수의 분모는 경로별 정답 개체 16개, 관계 점수의 분모는 경로별 정답 관계 6개다. 두 반복을 합쳐 계산한 수치이므로 독립 표본은 6문장이다. 출력 해시 일치는 이번 호출 쌍의 사실이며 `temperature=0`의 일반적 결정성을 뜻하지 않는다.

## 토큰 비용 추정

[OpenAI의 `gpt-4o-mini` 모델 페이지](https://developers.openai.com/api/docs/models/gpt-4o-mini)는 일반 입력 $0.15/100만 토큰, 캐시 입력 $0.075/100만 토큰, 출력 $0.60/100만 토큰으로 표시한다(2026-12-09 확인). 캐시 입력 토큰을 별도로 저장하지 않았으므로 **모든 입력을 일반 단가로 계산한 추정 상한**은 경로별 `14,832 × $0.15/1,000,000 + 1,014 × $0.60/1,000,000 = $0.0028332`이다. 두 경로의 추정 상한은 같다. 이 값은 API 청구 내역이 아니다.

## 해석과 제한

- 중앙값은 LangChain이 0.0651초 짧고 p95는 0.0713초 길다. 경로별 12회이며 네트워크·서버 변동을 분리하지 않았으므로 **속도 우열은 입증되지 않았다**.
- 두 경로의 토큰 수와 단순 합성 예문 라벨 대비 점수는 같다. LangChain 전환으로 모델 추출 정확도가 개선됐다고 주장할 수 없다.
- `22/22`는 인용 문자열의 **원문 부분문자열 일치** 검사다. 의미적 환각이나 법률 해석의 정확도를 검증한 지표가 아니다.
- 저장소의 검수 승인 `llm_nerre` 9건은 **이 합성 예문 실행**에 사용하지 않았다. 이후 사용자가 해당 표본의 외부 전송을 명시적으로 승인했고, [승인 표본 별도 비교](langchain_sdk_live_gold_comparison_2026-12-09.md)를 실행했다. 이 문서의 1.000 점수는 합성 예문에만 적용된다.
~~~~~

</details>

<details>
<summary>experiments/langchain_sdk_live_gold_comparison_2026-12-09.md · Git 원본 SHA-256 a771e307a9969b2472e688c6a704eba3af4aef545b77f8501d5e179059167c2f</summary>

~~~~~markdown
# 검수 승인 표본: 직접 SDK와 LangChain 실제 추출 비교 (2026-12-09)

## 목적과 조건

사용자가 저장소의 검수 승인 자유 텍스트 9건을 외부 API로 보내는 것을 명시적으로 승인한 뒤 실행했다. 대상은 [`extraction_gold_v1.jsonl`](../../data/data_extraction/extraction_gold_v1.jsonl)의 `route=llm_nerre`, `reviewStatus=APPROVED` 9건이다. 원본 파일 SHA-256은 `0d85b4ee2508841a088e9bdd54ab3e963a411b8481ad9be6ae0ba269ea8673bb`이다. **원문 텍스트만** 모델 입력에 넣었고 정답 라벨은 로컬 채점에만 사용했다.

두 경로는 같은 `gpt-4o-mini`, 시스템·사용자 프롬프트, JSON 모드, `temperature=0`, Pydantic 출력 스키마, 재시도 0회를 사용했다. 각 표본을 각 경로에서 두 번 호출했고, 반복 회차마다 호출 순서를 교대했다. 총 36회다. 실행 명령:

```powershell
.venv/Scripts/python.exe scripts/benchmark_langchain_extraction.py --mode live --dataset gold-llm --repeats 2
```

결과 원본: [`langchain_sdk_live_gold_2026-12-09.json`](langchain_sdk_live_gold_2026-12-09.json), SHA-256 `E5AA9315DE966E51589634A6086C83FA134736080CB2E32A8AE8D876EF193ABF`. 원본에는 호출별 시간·토큰 수·개체/관계 일치 건수·파싱 결과 해시만 저장했다. 원문, 모델 응답 전문, API 키는 저장하지 않았다.

## 실측 결과

| 지표 | 직접 OpenAI SDK | LangChain LCEL |
|---|---:|---:|
| 실제 호출 / 스키마 통과 | 18/18 | 18/18 |
| 응답 시간 중앙값 | 1.3680초 | 1.2228초 |
| 응답 시간 p95 (실행기 계산 방식) | 4.2047초 | 3.5306초 |
| 입력 토큰 | 23,646 | 23,646 |
| 출력 토큰 | 1,860 | 1,493 |
| 개체 TP / 예측 / 정답 | 17 / 24 / 20 | 18 / 22 / 20 |
| 개체 정밀도 / 재현율 / F1 | 0.708 / 0.850 / 0.773 | 0.818 / 0.900 / 0.857 |
| 관계 TP / 예측 / 정답 | 2 / 9 / 4 | 0 / 6 / 4 |
| 관계 정밀도 / 재현율 / F1 | 0.222 / 0.500 / 0.308 | 0 / 0 / 0 |
| 비어 있지 않은 인용 중 입력에 그대로 포함된 것 | 30/33 | 24/28 |

같은 표본·반복 번호의 파싱 결과 해시는 **14/18쌍 일치**했다. 다른 4쌍은 E0022, E0024, E0029에서 발생했다. 같은 프롬프트와 모델에 `temperature=0`을 줬어도 출력이 달라질 수 있음을 이번 측정에서도 확인했다.

## 비용 추정

[OpenAI 모델 페이지](https://developers.openai.com/api/docs/models/gpt-4o-mini)의 `gpt-4o-mini` 일반 입력 $0.15/100만 토큰, 출력 $0.60/100만 토큰을 적용했다(2026-12-09 확인). 캐시 입력 토큰을 별도로 기록하지 않았으므로 전부 일반 입력 단가로 계산한 **추정 상한**이다.

| 경로 | 계산 | 추정 상한 |
|---|---|---:|
| 직접 SDK | 23,646 × $0.15/1,000,000 + 1,860 × $0.60/1,000,000 | $0.0046629 |
| LangChain | 23,646 × $0.15/1,000,000 + 1,493 × $0.60/1,000,000 | $0.0044427 |

차이 $0.0002202는 이 실행의 **출력 토큰 차이**에서 왔다. API 청구 내역을 조회한 값이 아니며, 프레임워크가 일반적으로 토큰 비용을 줄인다는 근거가 아니다.

## 해석 한계

- 점수는 **원시 LLM JSON 출력**을 승인 라벨과 대조한 것이다. 운영 추출 경로의 규칙 기반 인용 구조화, 개체 병합, 근거 인용 필터와 Neo4j 적재를 포함하지 않는다. 기존 보고서의 파이프라인 최종 정확도와 직접 비교하지 않는다.
- 독립 표본은 9청크다. 두 번 반복해 분모가 개체 20, 관계 4로 보이지만, **고유 정답은 개체 10개·관계 2개**뿐이다. 특히 관계 점수의 경로별 차이는 E0024 한 청크의 출력 변동에 크게 좌우된다.
- 승인 표본은 과거 오류 분석과 수정에 사용된 **개발 표본**이다. 홀드아웃 일반화 성능이 아니며, 이 결과만으로 LangChain이 개체 추출에서 우수하거나 관계 추출에서 열등하다고 결론 내릴 수 없다.
- `30/33`, `24/28`은 원시 출력의 인용 문자열이 입력 문장에 그대로 있는지 본 수치다. 의미적 환각률이나 법률 판단 정확도가 아니다. 운영 파이프라인은 인용 검사를 추가로 수행한다.
- 응답 시간에는 네트워크와 모델 추론이 포함된다. 경로별 18회에서 LangChain의 중앙값과 p95가 낮았지만, 서버 변동과 출력 길이의 영향을 분리하지 않았다. **속도 우열도 확정할 수 없다.**
~~~~~

</details>
