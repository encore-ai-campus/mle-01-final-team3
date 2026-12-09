# OpenAI SDK와 LangChain 추출 호출 비교 (2026-12-09)

## 비교 대상과 방법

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

이 실험은 네트워크와 모델 추론을 제거한 **클라이언트 처리 시간** 비교다. 수 ms 차이를 실서비스 응답 시간이나 LLM 추출 정확도 개선으로 주장할 수 없다. 정답 라벨이 없으므로 환각률도 측정하지 않았다. 코드가 확인한 것은 고정 응답의 인용 문자열이 입력 문장에 포함되는지 여부뿐이다.

## 실 API 실행 상태

첫 `--mode live --repeats 3` 시도는 직접 SDK 6회와 LangChain 6회가 각각 `AuthenticationError` / `OpenAIAuthenticationError`로 실패했다. [실패 기록](langchain_sdk_live_2026-12-09.json)은 당시 키의 상태만 나타낸다. 키 교체 후의 실호출 측정은 [합성 예문 비교](langchain_sdk_live_synthetic_comparison_2026-12-09.md)와 [사용자 승인 표본 비교](langchain_sdk_live_gold_comparison_2026-12-09.md)를 따른다.
