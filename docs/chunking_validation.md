# 청킹 결과 검증 및 인계 (2026-11-26)

## 판정

이전에 발견한 두 PDF의 바닥글 혼입과 3단 표 열 순서 오류를 **파싱 원본에서 수정하고 해당 문서의 청크를 재생성했다.** 레지스트리 453개 문서가 모두 통합 JSONL에 있으며, JSON 파싱·중복 ID·부모 참조·원본 줄 범위 검사를 통과했다. 두 문서 외 451개 문서의 청크 바이트는 이전 결과와 동일하다. 전체 OCR 문서의 육안 검수와 팀 샘플 합의는 별도 단계다.

## 산출물

| 파일 | 내용 |
|---|---|
| `data/data_chunking/structured_chunks.jsonl` | 통합 결과 2,256,998건, 4,722,940,833바이트. Git 제외, 별도 저장소/Drive 전달 대상 |
| `data/data_chunking/chunk_schema.json` | 동일 릴리스의 JSON Schema. `table_role`과 원료 레코드 유형 포함 |
| `data/data_chunking/chunking_quality_log.jsonl` | ID 교정, OCR 재생성, 빈 페이지, 표 교정 및 전수 검사 요약 |
| `data/data_chunking/manifest.json` | 데이터·스키마 버전, 건수, 크기, SHA-256, 저장 위치 |
| `docs/chunking_samples_50.md` | 법령·고시·OCR·TXT·레코드 대표 50건과 파싱 원본 대조 결과 |

데이터 SHA-256: `f54ff455022b654e69d2f5b4c893ae0c34bd89f6e92f34cc842742bf2e1cf874`. 파일을 다시 읽어 계산한 해시가 매니페스트와 일치했다. `storage_uri`는 아직 `null`이며 업로드 후 실제 위치로 갱신해야 한다.

## 이번 교정

- 원본 법령에 항이 없고 호가 조에 바로 달린 512개 청크 ID에서 가상의 `P001`을 제거했다. 부모는 실제 조 또는 호 ID로 연결했다.
- OCR 문서 29개의 청크를 원본 `pages[].lines` 순서로 다시 생성했다. 이전에 건너뛴 내용 있는 81페이지를 복구했고, 실제 텍스트가 거의 없는 페이지 36건만 빈 페이지로 기록했다.
- 레지스트리의 기능성원료 TXT 보고서 394개를 소제목·줄 경계 기준 3,448개 청크로 추가했다. 식품원료 JSONL 13,880레코드도 추가했다.
- 제목 중복으로 누락됐던 고시 OCR 3개와 법령 API 1개를 별도 문서 ID로 포함했다.
- 필드 이름을 본문으로 잘못 넣었던 고시 별표를 원본 별표 내용으로 교체했다. 고시 별표 3개에는 부모 표와 하위 줄·행 청크 84개를 연결했다.
- **이번 수정:** 제2021-89호 고시 PDF 4쪽의 반복 바닥글 4줄을 파싱 원본에서 제거했다. 판단 안내서 PDF의 3단 표 54쪽은 원본 PDF 좌표로 각 열을 위에서 아래로 다시 추출했다. 두 문서를 재청킹해 통합 결과에 교체했다.

## 검증 결과

| 검사 | 결과 |
|---|---:|
| 레지스트리 문서 포함 | 453 / 453 |
| 통합 JSONL 레코드 | 2,256,998 |
| JSONL 파싱 오류·빈 줄·빈 본문 | 0 |
| 중복 `chunk_id`·고아 `parent_id`·다른 문서 부모 참조 | 0 |
| `source_id=document_id`, `source_chunk_id=chunk_id`, 레지스트리 경로 일치 | 전수 통과 |
| 구조화 법령 조·항·호·목 원문 필드 일치 | 4,522 / 4,522 |
| OCR 원본 페이지/줄 누락 또는 중복 | 29개 문서, 본문 1,499페이지 전수 대조 결과 0 |
| 첨부 원본 파일 대응 및 PDF 페이지 수 | OCR 29개 문서의 원본 29개 확인; PDF 24개 페이지 수 일치, HWPX 5개는 페이지 수 비교 대상 아님 |
| 이번 PDF 수정 대조 | 고시 4쪽 바닥글 제거 확인; 안내서 54쪽 열별 원문·순서 일치, PDF 텍스트 최소 98.14% 보존, 열을 넘는 청크 0 |
| 수정 범위 | 두 문서 청크 785→550건; 다른 451개 문서 청크 바이트 동일 |
| TXT 원본 줄 누락 또는 중복 | 394개 문서 전수 대조 결과 0 |
| 고시 별표 하위 청크의 원본 줄 누락 또는 순서 오류 | 3개 표 전수 대조 결과 0 |
| 카탈로그 `source_record_number` 범위 | 식품원료 1–13,880, 제품정보 1–46,501, C002 1–1,087,964, I1250 1–1,087,955 (그 외 단일 레코드 1건) |
| JSON Schema 검증 | 스키마 자체 및 앞 50,000건 검사 오류 0; 전체 건은 릴리스 생성기의 필수 필드·타입·참조 검사 통과 |
| 대표 청크 파싱 원본 대조 | 50 / 50 일치 |
| 대표 청크 종합 판정 | 50 PASS, 0 REVIEW (`docs/chunking_samples_50.md`) |

출력은 분할 조각이 아닌 **단일 통합 파일**이다. 카탈로그의 레코드 번호는 각 입력 문서에서 1부터 끝까지 연속이며, `source_path`와 `source_record_number`로 원본 행을 찾을 수 있다. 법령은 `article`·`paragraph`·`item`·`subitem` 및 `source_span`으로 위치를 확인한다. 항이 없는 조문의 호는 조에 직접 연결한다.

## 배포 전 확인할 사항

1. 이번 두 PDF의 오류는 수정·검증했다. 나머지 OCR 페이지 전체를 사람이 육안으로 검수한 것은 아니므로 전 문서의 OCR 의미 품질을 무조건 보증할 수는 없다.
2. 수정된 두 문서의 청크 ID와 분할 경계가 바뀌었다. 기존 ID를 사용한 온톨로지·Neo4j·RAG 인덱스는 새 파일 기준으로 다시 적재해야 한다.
3. 대표 50건의 파싱 원본 대조는 통과했지만, 브리프의 **팀 샘플 합의**는 별도 확인이 필요하다.
4. 대용량 파일의 실제 Drive 위치를 매니페스트 `storage_uri`에 입력하고, 업로드본의 크기와 SHA-256을 다시 확인해야 한다.

PDF 원본 재파싱은 `scripts/reparse_affected_pdfs.py`, 통합 재생성은 `scripts/reconcile_chunking_release.py`다. 전수 원본 범위 검사는 `scripts/verify_chunking_release.py`, PDF 대조는 `scripts/verify_reparsed_pdfs.py`, 샘플 대조는 `scripts/audit_chunking_samples.py`다. 통합 재생성에는 이전 전달본 `structured_chunks-001 (1).jsonl`과 당시 스키마·품질 로그가 입력으로 필요하다.


## 텍스트·레코드 분리 (2026-12-01)

`structured_chunks.jsonl` 2,256,998행 중 99.2%가 제품·원료 DB 레코드(`chunk_type=record`)여서, 텍스트를 읽거나 표본을 뽑을 때 레코드가 대부분을 차지했다. 원본은 그대로 두고 `src/data_chunking/chunk_store.py`로 나눴다. 원본 줄을 다시 직렬화하지 않고 그대로 복사하므로 행 수와 바이트 합계가 원본과 같다(2,256,998행 / 4,722,940,833 B).

| 파일 | 행 | 크기 | 용도 |
|---|---|---|---|
| `text_chunks.jsonl` | 18,263 | 20 MB | 법령·고시·해설서·사례. 임베딩·RAG 검색, 조항 색인 |
| `records/DOC-8E5CFCD60A.jsonl` (I1250) | 1,087,955 | 2.4 GB | 제품 → 그래프 결정론 매핑 |
| `records/DOC-D1DABDE9E3.jsonl` (C002) | 1,087,964 | 2.0 GB | 제품 원재료 → 그래프 결정론 매핑 |
| `records/DOC-6A72EB6512.jsonl` (I0030) | 46,501 | 287 MB | 건강기능식품 제품 |
| `records/` 나머지 7개 | 16,315 | 20 MB | 원료·영양 DB 등 |

- 각 파일의 행 수, chunk_type 분포, sha256은 `manifest.json`의 `split.parts`에 기록한다. `python -m src.data_chunking.chunk_store verify`로 다시 확인한다.
- 읽기는 `chunk_store.iter_chunks`를 거친다. 분리 파일이 있으면 필요한 파일만 열고, 없으면 원본을 읽는다. 추출 파이프라인, 조항 색인, 평가 샘플 적재 스크립트가 이 경로를 쓴다. 조항 색인 재생성은 수 분에서 1초 미만으로, 청크 1건 추출은 4.7GB 스캔에서 3초로 줄었다. 결과는 이전과 같다.
- **검색 색인**: `iter_retrieval_chunks()`는 기본적으로 텍스트 청크만 내보낸다. 레코드를 포함하면(`include_records=True`) 같은 품목제조보고번호는 한 번만 넣는다(우선순위 I1250 > C002). 원천 레코드 파일은 둘 다 그대로 두고, C002 원재료는 그래프의 `CONTAINS`로 연결한다.
- **층화 샘플**: `chunk_store sample` 또는 `pipeline --stratified N`을 쓴다. chunk_type마다 N건을 뽑고, record는 문서별로 나눠 한 데이터셋이 독차지하지 않게 한다. `--limit` 무작위 실행은 거의 전부 record가 된다.
- **공유**: 분리 파일을 Drive에 올린 뒤 `python -m src.data_chunking.chunk_store split --storage-base <Drive 기준 경로>`로 다시 실행하면 파일마다 `storage_uri`가 채워진다. 공유 위치가 아직 정해지지 않아 지금은 `null`이다.
- **원본 삭제 후(2026-12-01)**: 원본 `structured_chunks.jsonl`은 별도로 백업하고 작업 폴더에서 지웠다. 청크를 읽는 모든 스크립트(추출 파이프라인, 패턴 추출기, 조항 색인, 평가 샘플 적재, `audit_chunking_samples.py`, `verify_chunking_release.py`)가 분리 파일을 읽는다. `data/document_registry.csv`의 `chunk_path`도 분리 파일 기준으로 맞췄다(텍스트 443건 → `text_chunks.jsonl`, 레코드 10건 → `records/<document_id>.jsonl`). 청크를 다시 생성하면(`reconcile_chunking_release.py`) 원본이 새로 만들어지므로, 그 뒤에 `chunk_store split`을 다시 실행한다.
- **법령 원문 추가**: 코퍼스에 없는 법령은 `python -m src.data_chunking.add_law_documents <법령 JSON>`으로 넣는다. 입력은 국가법령정보센터 Open API의 법령 본문 JSON(최상위 키 `법령`)이다. 텍스트 청크·레지스트리·매니페스트·조항 색인을 한 번에 갱신하고, 같은 파일을 다시 넣으면 그 문서의 청크를 교체한다.

