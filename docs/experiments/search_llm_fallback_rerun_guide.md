# 규칙 + LLM 의심 조항 검색(guarded_v17_llm) 재확인 안내 — 판정 모델 팀용

2026-12-14 · 규칙 묶음 판 `7th-2026-12-14` · 브랜치 `feat/search-llm-fallback`

## 이번 판에서 바뀐 것 (7차 요청)

| 요청 | 반영 | 예 |
| --- | --- | --- |
| 4-라 규칙 | 몸속 대상(체지방·내장지방·뱃살·독소·노폐물·숙변·붓기·부기·셀룰라이트·어혈·혈전 …)과 바꾸는 서술(태우·배출·빼·빠지·분해·제거·녹이·없애 …)이 **붙어 있을 때만** 켠다. 바로 뒤에 부정('않습니다')이 오면 켜지 않는다. 켜지면 별표 1 제4호 라목(R021)을 바로 넣는다. 기능성 규칙이 함께 켜져도 따로 켜진다 | 켜짐: "체지방을 태우세요", "독소를 배출해 주는", "붓기를 빼 주는" / 안 켜짐: "물을 붓기만 하면", "간을 세게 하지 않아", "독소 걱정 없는" |
| 제3호(R012) 유지 | 사료 효능 같은 목 하나짜리 가설이 예약 3자리를 다 차지하지 않게 1자리만 둔다. 그래도 3호 가설이 켜졌는데 R012가 결과에 없으면 덧붙인다(3호 문지기를 통과할 때만, 건강기능식품은 제외) | "닭에게 홍삼을 먹여 키운 계란, 먹으면 면역력이 올라갑니다" → R012 |
| 5-자 "인정한" | '인정한·인정하는·인정했'도 인정 표현으로 본다. 결과 자리가 질병 조항으로 다 차 있어도 R032를 덧붙인다 | "식약처가 기능성으로 인정한 당뇨병 치료 원료" → R032 |

6차 요청(숫자 가설만 켜져도 LLM 호출, LLM 목 행 바로 넣기, 머리 행 결함, LLM 조항 앞에)은 그대로 있다.

## 다시 재는 순서

1. 최신 코드를 받는다.
   ```powershell
   git fetch origin
   ```
   ```powershell
   git switch feat/search-llm-fallback
   ```
   ```powershell
   git pull
   ```
2. `.env`에 `OPENAI_API_KEY`와 Neo4j 접속 정보가 있는지 본다(평소 검색 실행과 같다).
3. 같은 조건을 맞춘다(PowerShell).
   ```powershell
   $env:DENSE_VECTOR_BACKEND = "numpy"; Remove-Item Env:SEARCH_LLM_FALLBACK, Env:SEARCH_LLM_MODEL -ErrorAction SilentlyContinue; $env:SEARCH_LLM_CACHE = "tmp/retrieval/llm_cache_run1.jsonl"
   ```
4. 점검을 돌린다. 모든 줄이 `[통과]`여야 한다.
   ```powershell
   uv run python -m scripts.check_llm_fallback_setup --search
   ```
   `--search`는 예시 문구 8개를 실제로 검색한다(약 3분, LLM 몇 번 호출). 빼면 설정·규칙만 몇 초에 본다.
5. 평소처럼 검색 결과를 만든다. 입력 형식은 `scripts.capture_initial_search`와 같다(`id, text, productCategory, recognitionNo, asOfDate`).
   ```powershell
   uv run python -m scripts.capture_initial_search --input <입력.jsonl> --index-version dense-kure-v1-8b418a58-178dd5f712d2-ctx-v2-annex-heading-noparent-meta-d3ba3904c924-cfg-903c9969b549 --legal-strategy guarded_v17_llm --out-dir <출력 폴더>
   ```
6. 3회 반복으로 흔들림을 보려면 회마다 3단계의 `SEARCH_LLM_CACHE`를 새 파일 이름(`..._run2.jsonl`, `..._run3.jsonl`)으로 바꾼다. 같은 파일을 쓰면 저장된 LLM 답을 다시 써서 세 번 모두 같게 나온다.

## 같은 결과가 안 나올 때 볼 곳

- 점검 1단계 `규칙 묶음 판`이 `7th-2026-12-14`가 아니면 코드가 옛 판이다.
- `DENSE_VECTOR_BACKEND`가 `pgvector`면 벡터 순위가 조금 달라 예약 행이 바뀔 수 있다.
- LLM 답은 같은 문구라도 회마다 약 15%가 바뀐다(§9, 3회 중 85% 같음). 규칙(4-라·5-자·3호 유지)은 LLM과 무관하게 매번 같다.
- 이 브랜치는 main보다 뒤처져 있다(21커밋). main 기준 다른 실험과 섞어 비교하지 않는다.

## 확인을 부탁하는 것

- 46행 중 4-라·3호 누락 4행·"인정한" 행이 풀렸는지.
- v17이 맞힌 100행에서 잃은 행이 없는지.
- 적합 문구에서 R021이 새로 붙은 행(예: 붓기·독소를 말하지만 정상인 문구)이 있는지.
