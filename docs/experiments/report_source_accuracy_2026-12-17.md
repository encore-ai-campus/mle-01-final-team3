# 보고서 근거 출처 정확도 점검 (2026-12-16 ~ 12-17)

## 한 줄 요약

DB에 저장된 AI 검토 보고서 70개, 근거 59개를 원문과 대조했다. 근거 단위 출처 정확도는 **96.6% (57/59)** 이다.
틀린 2건은 모두 '조의N' 조항 번호가 빠진 같은 원인이었다. 원인은 청크 데이터에서 고쳤고(b3491e7, PR #207), 검색 색인·Neo4j·Agent DB에도 반영했다.

화면 캡처와 대조 결과 파일: [report_source_accuracy_evidence_2026-12-17.md](report_source_accuracy_evidence_2026-12-17.md)

## 점검 목표

1. 근거마다 법령명·조항·청크 ID·원문이 보고서에 들어 있는지 확인
2. 인용한 조항과 인용문이 실제 원문과 맞는지 대조 → 출처 정확도

## 점검 방법

- 도구: `scripts/audit_report_evidence.py` (테스트: `tests/test_audit_report_evidence.py`)
- 입력: 백엔드 DB `reports` 표의 `findings[].sources` 전부 (또는 `--report-json` 파일)
- 기준 원문: `data/data_chunking/text_chunks.jsonl` (청크 저장소)
- 근거 하나마다 확인하는 항목

| 검사 | 뜻 |
|---|---|
| CHUNK_ID_MISSING | 근거에 청크 ID가 없다 |
| CHUNK_NOT_FOUND | 청크 ID가 청크 저장소에 없다 |
| DOCUMENT_MISMATCH | 근거의 문서 ID와 청크의 문서가 다르다 |
| TEXT_MISSING | 인용문(lawText)이 비어 있다 |
| TEXT_NOT_IN_SOURCE | 인용문이 청크 원문 안에 없다 (공백 무시, 가운뎃점 표기 통일) |
| ARTICLE_MISMATCH | 인용 조항(제N조(의M))이 청크의 조·가지 번호와 다르다 |
| SPAN_MISMATCH | 근거의 조항 위치(sourceSpan)가 청크와 다르다 |
| PAGE_MISMATCH | 쪽 번호가 청크와 다르다 |

실행 예 (보고서는 실행 ID·검토 ID·JSON 파일 중 하나로 꼭 지정한다. DB 주소는 `--database-url` 또는 환경 변수 `DATABASE_URL`):

```powershell
uv run python -m scripts.audit_report_evidence --run-id run_125 --out output/report_audit/run_125
uv run python -m scripts.audit_report_evidence --review-id revw_074 --out output/report_audit/revw_074
uv run python -m scripts.audit_report_evidence --report-json report.json --out output/report_audit/json
```

DB 보고서 전체를 한 번에 도는 옵션은 없다. 70개 전체 점검은 검토 ID 목록을 DB에서 읽어 스크립트의 `load_db_reports`·`audit_reports`·`write_outputs` 함수를 차례로 불러 돌렸다.

결과로 `evidence.csv`(근거별 대조표), `mismatches.csv`(불일치 목록), `summary.json`(집계)이 나온다.

## 결과 (2026-12-16, DB 보고서 70개)

| 단위 | 일치 / 전체 | 정확도 |
|---|---|---|
| 근거 | 57 / 59 | **96.6%** |
| 보고서 (근거가 있는 보고서) | 54 / 55 | 98.2% |

항목별:

| 항목 | 결과 |
|---|---|
| 청크 ID 있음·저장소에 존재 | 59 / 59 (100%) |
| 문서 일치 | 59 / 59 (100%) |
| 인용문 있음·원문에 포함 | 59 / 59 (100%) |
| 쪽 번호 일치 | 59 / 59 (100%) |
| 조항 번호 일치 | 57 / 59 (96.6%) |

목표 1(근거에 법령명·조항·청크 ID·원문이 들어 있는지)은 저장 데이터 기준으로 빠진 근거가 0개다. 화면 표시는 revw_074 보고서로 확인했다(증빙 문서 참고).

## 불일치 2건과 원인

- 보고서: run_048 (revw_027, 쏘팔메토 문구, 적합 판정)
- 근거: 「건강기능식품에 관한 법률 시행규칙」 청크 `c7db9cc3644c38da:A020:P001:I001:V002`, `...:I002:V002`
- 보고서 인용: "제20조 제1항 제1호", "제20조 제1항 제2호"
- 실제 조항: **제20조의3** 제1호, 제2호

원인: 청크를 만들 때(`structured_chunks._law_chunks`) 항·호·목 청크의 조항 위치(source_span)에 '의N'을 빼고 적었다.
보고서 인용은 이 source_span을 그대로 쓰므로 "제20조의3"이 "제20조"로 찍혔다.

- 영향: 법령 문서 13개, 청크 653개의 조항 위치, 청크 472개의 상위 연결(parent_id)
- 위반 코드 판정에는 영향 없음 (위반 코드는 법 제8조 제1항 제N호만 보고 정한다)

## 조치

| 대상 | 조치 | 확인 |
|---|---|---|
| 청크 코드 | `law_positions.normalize_positions`에서 조의N 조항 위치·상위 연결 보정 (b3491e7, PR #207) | 청크 ID·순서 그대로, source_span 653개·parent_id 472개만 바뀜, 다시 돌려도 같은 결과 |
| 청크 파일 | `text_chunks.jsonl` 다시 생성, manifest sha `e43aa2ec20f0…` | `split_law_annexes --check` 통과 |
| 검색 색인 | 새 청크로 dense 색인 재생성(바뀐 653개만 다시 인코딩), BM25 캐시 재생성 | 색인 로드·벡터 대조 정상 |
| Neo4j(Aura) | Chunk.source_span 653개 갱신 | 새 파일과 13,730개 대조 불일치 0 |
| Agent DB(pgvector) | 새 색인 적재(23,625행) | 검색 결과 인용이 "제20조의3 제1호/제2호"로 나옴 |

## 재검토 확인 (2026-12-17)

revw_027을 운영 워커와 같은 과정(guarded_v17_llm, 그래프·계획 단계 켬)으로 다시 검토했다. DB에는 쓰지 않았다.

- 판정: 적합 (이전과 같음, 인정번호 2008-15의 인정 기능성과 같은 문구)
- 근거: 0개. 제20조의3 청크는 후보로 찾았지만 최종 근거로 고르지 않았다.
- 대조 결과: 근거 0개, 불일치 0개 → 이 보고서로는 고친 인용이 찍히는 모습을 볼 수 없었다.
- 대신 해당 청크의 조항 위치가 지금 "제20조의3 제1호", "제20조의3 제2호"인 것을 확인했다.

## 남은 일

- 보고서 화면 확인: revw_074로 확인함 (법령명·조항·원문 표시, 원문 PDF와 일치). 보고서 PDF 저장본도 판정·위반 유형·근거 법령명이 화면과 같음 (캡처는 근거 법령명 줄까지)
- DB의 기존 보고서 run_048은 고치기 전 기록이라 대조하면 계속 불일치 2건으로 나온다
- "고친 뒤 정확도"를 내려면 70개를 모두 다시 검토해 다시 대조해야 한다 (모델 호출 70회, 30분 이상)
- 팀원은 새 청크 파일·색인으로 바꾸고, pgvector를 쓰면 `scripts/load_pgvector_index.py`로 다시 적재해야 한다
