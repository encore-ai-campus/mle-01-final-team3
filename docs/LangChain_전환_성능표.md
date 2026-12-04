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
