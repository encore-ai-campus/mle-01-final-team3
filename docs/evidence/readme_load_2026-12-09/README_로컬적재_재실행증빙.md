# README 로컬 적재 재실행 증빙 (2026-12-09)

## 범위

- 대상: 로컬 Neo4j `kgeval`. 팀 Aura에는 쓰지 않았다.
- 기준 코드: 로컬 `main` `a7fa1a8` (`origin/main` `e5a4c30`과 비교해 README·로더·마이그레이션·스냅샷 스크립트 변경 없음).
- 입력: `output/extraction_core/{legal,structured,llm}.jsonl`. 세 파일은 추적된 `data/data_extraction/core_20261204/`의 대응 파일과 SHA-256이 같다.

| 입력 | SHA-256 |
| --- | --- |
| `legal.jsonl` | `0a31def6708a4f71deac1e1623af237b39ac88ed1e0463cc86ffb0db13c06893` |
| `structured.jsonl` | `f0e45650f44f237c8583dbad3bda8e082683d32520d897f56b649bdd11575522` |
| `llm.jsonl` | `4120148486417e58490e5be51e2dee2ef852993d6796441496ac165939936e2c` |

## 실행 경과

1. README의 세 파일 `--dry-run`은 종료 코드 0, 입력 14,964행, `invalid_records=0`이었다. README 명령의 기본 `--evidence all`은 실제 적재의 `--evidence text`와 Evidence 예상 건수가 다르다. 실제 적재와 같은 조건의 [dry-run 결과](dry_run_text.json)는 Evidence 618건을 보고한다.
2. 적재 전 [스냅샷](before.json)은 노드 54,418개, 관계 98,895개, 조항 출처 불일치 69건, 짝 조항 26쌍이었다.
3. README의 위반 유형 시드 명령은 종료 코드 0이었다. 출력은 코드 31개, 연결 60개, `links_written=60`이다. 시드 후 [스냅샷](after_seed_before_loader.json)에는 노드 54,448개, `DEFINED_BY` 52→64개, 짝 조항 26→32쌍이 기록됐다.
4. README의 추출 로더 명령은 **적재 전에 실패**했다. 기존 `ViolationType(code, rule_version)` RANGE 인덱스와 로더가 만드는 유일성 제약이 충돌했다(`Neo.ClientError.Schema.IndexAlreadyExists`).
5. `scripts.migrate_violation_type_unique --target local --database kgeval --dry-run`은 중복 그룹 0, 필수 키 누락 0, `drop_index=true`를 확인했다. 실제 마이그레이션은 `status=created`, `replaced_index=true`로 끝났다. 재확인은 `status=existing`이다.
6. 마이그레이션 후 README 로더를 `--evidence text`로 다시 실행했다. [실행 결과](loader_run.json): 14,964행, 45.7초, `invalid_records=0`, `write_failed_rows=0`, `db_unmatched_rows=0`. 제외 1,597행은 키 누락 1,137행과 연결 대상 누락 460행이다. 상세 제외 파일은 Git 제외 경로 `output/extraction_core/readme_kgeval_rejects_20261209.jsonl`에 있다.
7. 적재 후 [스냅샷](after.json)은 노드 69,721개, 관계 113,680개, 조항 출처 불일치 0건이었다. 중복 위반 유형 키·중복 관계 쌍·출처 없는 Evidence·문서 없는 Chunk·청크 없는 조항·필수 키 누락은 모두 0이었다.
8. 같은 로더를 다시 실행한 [결과](loader_repeat.json)와 [두 번째 스냅샷](after_repeat.json)에서 노드·관계 및 모든 무결성 필드가 첫 적재 후와 동일했다. 재적재 시 새 노드·관계가 늘지 않았다.

## 남은 검사 차이

`scripts.graph_load_snapshot compare`는 적재 후와 재적재 후를 비교해도 종료 코드 1이다. 두 스냅샷 사이에 실제 수량 차이는 없지만, 스크립트가 짝 조항 수를 26쌍으로 고정하고 시드 노드의 로더 속성 0건을 요구하기 때문이다. 현재 값은 각각 32쌍, 2건이다. 그 2건은 적재 전에도 존재한 코드 `3`, `4-라` 노드의 `load_source`·`entity_id` 속성이다. 따라서 이 비교 스크립트의 통과를 이번 적재의 증빙으로 제시하지 않는다.

## README 시연 적합성

README의 1~6단계는 **초기 환경 구축 순서**다. 실제 영상의 클릭 순서, 로그인 계정, 예시 입력, 기대 화면, 검증 지점은 별도로 안내하지 않는다. 적재 단계에는 기존 로컬 DB의 인덱스 마이그레이션과 전후 스냅샷이 빠져 있고, dry-run에도 `--evidence text`가 빠져 있다. `DENSE_VECTOR_BACKEND=pgvector` 사용 시 Agent DB의 `chunk_embeddings` 적재·색인 버전 확인도 README에 없다. 영상 진행에는 `docs/기획/PoC_시연_시나리오 v1.0.md`를 함께 확인해야 하며, 그 문서의 재검토 적합 결과는 실제 실행으로 검증한 뒤 사용해야 한다.

여기서는 로컬 `kgeval`의 적재와 재적재만 확인했다. Aura 재적재나 프런트→백엔드→Agent 전체 시연 성공의 증빙으로는 쓸 수 없다.
