# search_evidence Python 어댑터

초기 입출력 계약은 [벡터 검색 설계 §11](벡터_검색_설계_v0.2.md)에 정리돼 있다. 현재 필드와 대상별 동작은 [`evidence_contract.py`](../../src/retrieval/evidence_contract.py) 및 [`search_evidence.py`](../../src/retrieval/search_evidence.py)를 따른다. HTTP 엔드포인트 없이 Supervisor와 같은 Python 프로세스에서 호출한다.

**현재 구현 구분:** 이 모듈의 `initialize_search()` 기본값은 `retriever="fused"`, `legal_strategy="v7.1"`, `graph_expansion=False`다. 심의 워커는 live 실행 시 `fused`(설정 가능), `guarded_v17_llm`(설정 가능), `graph_expansion=True`를 명시한다. 워커와 같은 결과를 재현하려면 직접 호출에도 그 설정과 색인 버전을 명시한다. 검색 서비스는 `LEGAL_PROVISION`, `REFERENCE_CASE`와 인정번호가 확인된 건강기능식품의 `PRODUCT_FACT`를 지원한다. `ALLOWED_PHRASE`는 지원하지 않는다. [워커 구현](../../src/supervisor/review_worker.py), [제품 사실 조회](../../src/retrieval/product_fact_lookup.py).

## 시작 시 한 번 초기화

```python
from src.retrieval.search_evidence import initialize_search, search_evidence

initialize_search("<정확한 색인 버전>")  # 기본 fused; 모델·색인·BM25를 미리 적재
```

Dense만 사용하려면 `initialize_search("<정확한 색인 버전>", retriever="dense")`를 사용한다. 색인 디렉터리 경로가 아니라 해당 디렉터리의 이름을 전달한다. `index_root`, `chunk_path`, `source_root`는 배포 환경 경로를 지정하는 선택 인자다.

PoC의 30건 색인을 선택하는 예(현재 원문 청크 해시와 일치할 때만 사용 가능):

```python
from pathlib import Path
from src.retrieval.search_evidence import initialize_search

index_dir = Path(Path("tmp/retrieval/q01_small_index_path.txt").read_text(encoding="utf-8").strip())
initialize_search(index_dir.name, index_root=index_dir.parent)
```

초기화를 생략하면 첫 유효 요청에서 지연 적재한다. 요청에 `indexVersion`이 없으면 해당 실행 환경에서 사용 가능한 완성된 전체 색인 중 최신 버전을 한 번 선택하고 고정한다. 스모크 색인은 자동 선택하지 않는다. 전체 색인을 사용한 후속 평가는 [83건 검색 평가](../experiments/검색평가_100건_재순위화비교_2026-12-15.md)에 기록돼 있다. 새 환경에서는 색인 파일이나 pgvector·Neo4j 적재본이 실제로 있는지 확인하고 버전을 명시한다.

## 문장별 함수 호출

```python
request = {
    "schemaVersion": "1.0",
    "requestId": "search-001",
    "runId": "review-001",
    "stage": "AI_SCREENING",
    "claim": {
        "sentenceId": "s1",
        "text": "일반식품 광고",
        "context": "",
        "startOffset": 0,
        "endOffset": 7,
    },
    "product": {
        "title": "테스트 제품",
        "productCategory": "GENERAL_FOOD",
        "mainIngredients": [],
        "identifiers": None,
    },
    "searchTargets": ["LEGAL_PROVISION", "REFERENCE_CASE"],
    "filters": {},
    "asOfDate": "2026-12-01",
    "datePolicy": "IN_FORCE",
    "topK": {"LEGAL_PROVISION": 5, "REFERENCE_CASE": 3},
}

result = search_evidence(request)
print(result.status)
payload = result.model_dump(mode="json")  # 계약의 camelCase 키를 갖는 dict
```

`SearchRequest` 객체도 입력으로 받는다. 모델은 `src.retrieval.evidence_contract`에서 import한다. `product.identifiers`는 미확인 시 null, 확인된 값은 이름을 키로 갖는 문자열/null 객체다. 원료·번호·날짜를 추정하지 않는다.

입력의 모든 필드·enum·날짜·topK를 검증한다. `claim` 오프셋은 Unicode 코드 포인트 기준이며 `endOffset-startOffset == len(text)`여야 한다. 전체 광고 원문과의 위치 일치는 호출자가 검증한다. JS의 UTF-16 인덱스는 변환해야 한다. `filters.chunkTypes`만 지원하고 다른 필터는 `UNSUPPORTED_FILTER`로 실패한다. 검색 질의는 원문 text와 비어 있지 않은 context를 줄바꿈으로 연결한다.

### 광고 원문에서 법령 후보 보완 (2026-12-02 구현 기록)

아래 `ad-copy-legal-v2`와 최대 2개 파생 질의 설명은 당시 구현 기록이다. 현재 심의 워커의 기본 전략은 `guarded_v17_llm`이며, 그 뒤에 추가된 규칙·LLM 보완은 [근거 검색 전략](근거검색_전략.md)과 [실험 기록](../experiments/검색규칙_LLM_의심조항_실험_2026-12-14.md)을 따른다. 이 절의 규칙 목록을 현재 전략의 전체 규칙으로 사용하지 않는다.

원문 검색에 더해 `LEGAL_PROVISION`에는 `ad-copy-legal-v2` 전략을 적용한다. 원문에서 원재료 효능·질병 예방/치료·일반식품의 기능성 표현·첨가물 무첨가·비교 표현이 감지되면(비교 표현은 `최초`와 `1위`만 해당하며, `최고`·`유일`·`넘버원`·다른 순위는 일반 맛 표현과 겹쳐 제외) 최대 2개의 법령 조회용 파생 질의를 만든다. 기존 세 규칙을 먼저 적용하고 새 두 규칙을 뒤에 둔다. 이는 위반 판정이 아닌 검색 가설이며, 원문·오프셋·제품 사실을 수정하지 않는다. 표현 목록은 유한하므로 모든 광고 유형을 포괄하지 않는다.

각 질의는 같은 색인과 기준일·날짜 정책·필터로 최소 100건의 후보를 조회한다. 원문과 파생 질의의 후보를 청크 ID 기준으로 RRF(k=60) 병합한 뒤 기존 적용성·판정 조항 우선 정렬을 적용한다. 법령 대상은 같은 우선순위 묶음 안에서 실제 조항 위치가 있는 청크를 페이지 위치만 있는 청크보다 앞에 둔다. 참고 사례에는 파생 질의와 조항 우선 정렬을 적용하지 않는다.

법령 확장이 실행되면 `score.retrieval`은 질의 간 RRF 점수이며, 원문 검색만 실행되면 기존 검색기 점수다. 최종 순서에는 규칙 기반 우선 정렬도 반영되므로 점수 내림차순과 다를 수 있다. `score.rerank`는 학습형 리랭커를 실행하지 않아 계속 null이다. `indexVersion`은 색인 버전이며 전략 버전과 별개다. 실제 원문 검색어·파생 질의·전략 버전·후보 수는 `evidence search queries` 로그에 남긴다. 후보가 없으면 근거를 합성하지 않으며 기존 NO_MATCH 처리를 유지한다.

당시 광고 문구 5건과 꿀 문구의 비교 검증 명령은 `python -m scripts.verify_ad_copy_retrieval --retriever bm25`였다. 전체 Dense 색인을 사용할 수 있는 환경에서는 `--retriever fused --index-version <버전>`으로 실행할 수 있다. 후속 검색 결과는 [벌꿀 검색 비교](../experiments/벌꿀광고_검색전략_6가지비교_2026-12-04.md)와 [법령 검색 68건](../experiments/법령근거검색_4단계_68건_2026-12-03.md)을 참고한다.

## 응답과 실패

- 반환 타입은 `SearchResult`이며 dict가 필요하면 `model_dump(mode="json")`를 사용한다.
- `targetStatuses`는 요청 대상별 `{status, count, failure}`이다. 전체 status는 FOUND/NO_MATCH/PARTIAL/FAILED로 집계한다. NO_MATCH는 검색 정상 완료이며 적합 판정이 아니다.
- LEGAL_PROVISION은 law, REFERENCE_CASE는 reference 범위에서 각각 topK까지 검색한다. 결과는 요청 대상 순서와 각 대상 검색 순서를 유지한다.
- 그래프 짝 조항(`initialize_search(..., graph_expansion=True)`, 심의 워커가 사용): LEGAL_PROVISION topK 결과 뒤에, 각 결과와 **위반 유형 하나**로 묶인 짝 조항을 Neo4j `(ViolationType)-[:DEFINED_BY]->(LegalProvision)`에서 찾아 덧붙인다. 별표 1 행 → 법 제8조제1항 해당 호, 유형이 하나뿐인 호 → 별표 1 행이며 제5호처럼 유형이 여럿인 호는 확장하지 않는다. 짝 조항도 같은 범위·날짜 정책·`filters`·원문 대조를 통과해야 하고, `score.retrieval`은 출발 결과 값을 물려받으며 `supportingSources`에 출발 청크를 적는다. 따라서 LEGAL_PROVISION `count`는 topK보다 클 수 있다. Neo4j 장애·지연(쿼리 2초, 연결 5초)은 실패가 아니라 확장 생략이며 60초 동안 그래프 조회를 쉰다. 설정: `SEARCH_GRAPH_EXPANSION=off`, `SEARCH_GRAPH_NEO4J_URI/_USER/_PASSWORD`(없으면 `NEO4J_LOCAL_*`), `SEARCH_GRAPH_NEO4J_DATABASE`(기본 `kgeval`). 구현: `src/retrieval/graph_expansion.py`.
- `PRODUCT_FACT`는 건강기능식품이고 확인된 `product.identifiers.recognitionNo`가 있을 때 구조화 원자료에서 인정번호로 조회한다. 조건이 없거나 일치 항목이 없으면 대상 상태는 `NO_MATCH`이고, 필요한 원자료가 없는 환경에서는 `SOURCE_NOT_FOUND`로 실패한다. `ALLOWED_PHRASE`는 `UNSUPPORTED_TARGET`이다. 지원 대상의 성공 결과와 함께 요청하면 전체 상태는 `PARTIAL`이 될 수 있다. 미지원 대상만 요청하면 모델을 적재하지 않고 `FAILED`를 반환한다.
- 한 대상에서 시간 초과·검색 오류·출처 검증 실패가 발생하면 해당 대상의 미완료 결과는 전부 버리고 나머지 대상 결과를 유지한다. TIMEOUT/SEARCH_ERROR만 재시도 가능한 오류로 표시한다.
- `quote`는 로드한 원본 청크 text 전체이며 오프셋은 `[0, len(text))`다. 청크 ID·원문·출처 위치를 대조하고 저장된 원천 파일 존재를 확인한다. 인용·위치가 다르거나 원천 파일이 없으면 SOURCE_VERIFICATION_FAILED이다.
- `evidenceId=null`, `score.rerank=null`, `applicability=UNVERIFIED`를 반환한다. `conditions`는 공통 문서면 `[]`, 건강기능식품 전용 문서(`01_건강기능식품/` 폴더, `law/건강기능식품*` 법률·시행령·시행규칙·기준규격 고시)면 `["productCategory=HEALTH_FUNCTIONAL_FOOD"]`이다.
- 제품 적용성 재정렬: 각 대상에서 `max(topK, 100)`개 후보를 검색한 뒤, `product.productCategory`에 적용되지 않는 전용 문서(예: 일반식품·어린이 기호식품 요청의 건강기능식품 전용 기준)를 제거하지 않고 원래 순서를 유지한 채 뒤로 보내고 topK를 자른다. 식품표시광고법 제8조제1항제3호처럼 "건강기능식품"이 나오는 공통 조항과 혼합 사례집은 순위를 바꾸지 않는다. 구현: `src/retrieval/product_applicability.py`.
- 적용 조건을 검증하는 기능이 없으므로 검색 점수나 날짜 상태만으로 CONFIRMED/CANDIDATE를 부여하지 않는다. 공식 URL은 현재 색인에 없어 null이다.
- 날짜 정책을 실제로 적용한 temporalStatus/effectiveFrom/effectiveTo를 반환한다. UNKNOWN 후보는 현행으로 단정하지 않는다. 법령 조항 표시가 없는 페이지 기반 자료의 citation은 null이다.
- 실제 색인 선택 전에 실패하면 indexVersion=null이다. 입력 오류에서는 파싱 가능한 ID·날짜·정책만 반환하며, 응답 schemaVersion은 지원하는 `"1.0"`이다. 지정된 버전을 못 찾거나 손상됐으면 INDEX_NOT_FOUND/INDEX_INVALID로 실패하고 최신 버전으로 대체하지 않는다.
- fused 응답 indexVersion은 `bm25-<TOKENIZER_VERSION>+<dense 버전>`이다. 같은 fused 서버 설정에서 이 값을 다음 요청의 indexVersion으로 그대로 사용할 수 있다. Dense 버전만 지정해도 해당 색인을 서버에 설정된 fused/dense 방식으로 검색한다.
- 시작 시 `initialize_search()`의 오류는 `SearchFailure` 예외로 호출자에게 알려 서비스를 준비되지 않은 상태로 유지한다. 정상 요청 경로의 오류는 FAILED 응답으로 반환한다. 전체 FAILED를 백엔드 SEARCH_FAILED로 알리는 책임은 호출하는 Agent에 있다. 어댑터 자체는 HTTP 통지를 보내지 않는다.

## 적재와 재사용 범위

`initialize_search()`를 같은 설정으로 다시 호출해도 성공적으로 적재한 색인은 재사용한다. 같은 서비스의 서로 다른 색인도 모델 설정이 같으면 같은 임베더를 공유한다. 동시 첫 호출은 잠금으로 하나만 적재하고, 같은 인코더의 검색 호출도 직렬화한다. 실패한 초기화는 캐시하지 않아 수정 후 재시도할 수 있다.

기본 색인은 새 버전이 파일 시스템에 생겨도 자동 변경하지 않는다. 바꾸려면 `initialize_search("<새 버전>")`로 명시적으로 선택한다. 프로세스마다 별도 캐시이므로 워커를 여러 개 실행하면 워커 수만큼 모델이 적재된다. 명시적으로 사용하는 버전들은 프로세스가 종료될 때까지 메모리에 유지되므로 운영 시 사용하는 버전 수를 제한한다.

서로 다른 독립 런타임이 필요하면 `EvidenceSearchService(...)` 객체를 생성하고 `service.initialize()` / `service.search_evidence()`를 호출할 수 있다. 직접 만든 서비스는 모듈 전역 서비스와 캐시를 공유하지 않는다.

기존 `src/supervisor/fixed_review.py`의 고정 근거 파일 형식은 이 최종 계약과 다르다. 이 어댑터를 추가한 것만으로 기존 고정 근거 판정 흐름이나 백엔드 Source 계약이 바뀌지는 않는다.

## 검증

```powershell
uv run python -m pytest tests/test_evidence_contract.py -q
uv run python -m pytest -q
```

어댑터 테스트는 결정적 가짜 임베더와 실제 임시 색인·메타데이터·원천 파일을 사용한다. 전체 임베딩 색인을 새로 만들지 않는다.

최종 검증: 어댑터 전용 29건 통과. 현재 작업 트리 전체 테스트는 230건 통과, PostgreSQL 환경이 필요한 8건 skip, 실제 모델 slow 테스트 1건 deselect, 15개 subtest 통과였다. 기존 Starlette/AnyIO deprecation 경고 1건이 있다. 독립 리뷰에서 확인한 시간대 없는 색인 생성 시각 처리도 회귀 테스트로 검증했다.

2026-12-01 실제 모델 검증에서는 기존 30건 색인이 현재 원문 해시와 달라 INDEX_INVALID로 차단됐다. 검증을 우회하지 않고 현재 원문의 Q01 정답 2건과 참고 청크 1건으로 `tmp/retrieval/adapter_smoke/` 아래 3건 테스트 색인을 만들었다. 두 번의 초기화와 두 번의 검색에서 색인 적재는 한 번만 수행됐고, Q01 정답 검색과 응답 일치가 확인됐다. 초기화 약 16.32초, 첫 검색 0.188초, 두 번째 검색 0.138초였다. [검증 기록](../../data/data_evaluation/retrieval_poc_runs/search_evidence_adapter_Q01_20261201.json).

이 검증 색인을 재사용하려면:

```python
import json
from pathlib import Path
from src.retrieval.search_evidence import initialize_search

record = json.loads(Path(
    "data/data_evaluation/retrieval_poc_runs/search_evidence_adapter_Q01_20261201.json"
).read_text(encoding="utf-8"))
initialize_search(
    record["response"]["indexVersion"],
    index_root=Path("tmp/retrieval/adapter_smoke"),
    retriever="fused",
)
```

3건 색인은 계약·재사용 동작 확인용이며 검색 품질 평가용은 아니다. 원문 청크 파일이 또 바뀌면 이 색인 역시 새로 만들어야 한다.
