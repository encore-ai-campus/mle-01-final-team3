# 적재 중 강제 종료 후 재실행 복구 시험 (2026-12-11)

## 결론

적재를 노드 단계와 관계 단계에서 한 번씩 강제로 끊은 뒤 같은 명령으로 다시 실행했다. 최종 DB는 한 번에 끝까지 적재한 DB와 노드 수, 관계 수, 모든 무결성 지표가 같았다. 한 번 더 재실행해도 변화가 없었다. 끊긴 동안 생긴 반쪽 데이터는 재실행으로 채워졌고, 중복으로 남은 것은 없었다.

## 범위

- 대상: 로컬 Neo4j Enterprise 2026.10.2에 새로 만든 빈 DB `recoveryclean`, `recoverycrash`. 기존 `core`·`kgeval`·팀 Aura에는 쓰지 않았다.
- 코드: `e744832` 기준. 로더(`src/graph_loading/extraction_loader.py`)는 수정하지 않았다.
- 입력: `output/extraction_core/{legal,structured,llm}.jsonl` 14,964행, `--evidence text`. SHA-256 앞 16자리는 `0a31def6708a4f71`, `f0e45650f44f237c`, `4120148486417e58`이며 [README 적재 증빙](../readme_load_2026-12-09/README.md)의 입력과 같다.
- 준비: 두 DB 모두 `scripts.load_violation_type_seed_to_neo4j --target local`로 위반 유형 시드를 먼저 넣었다(노드 173개, 관계 258개).
- 실행: [`run_recovery_test.py`](run_recovery_test.py). 0.2초마다 DB 수량을 조회하다가 조건이 맞으면 로더 프로세스를 운영체제 수준에서 즉시 종료(Windows `TerminateProcess`)했다.

## 결과

| 단계 | 노드 | 관계 | 비고 |
| --- | ---: | ---: | --- |
| 기준: `recoveryclean` 한 번에 적재 (60.1초) | 36,375 | 36,616 | 무결성 지표 모두 0 |
| 1차 강제 종료: 노드 단계 (19.6초 시점) | 5,184 | 258 | 문서 없는 청크 2,000, 청크 없는 조항 990 |
| 2차 강제 종료: 관계 단계 (35.5초 시점) | 36,375 | 3,258 | 문서 없는 청크 12,925, 추적 안 되는 Evidence 618 |
| 재실행 (49.6초) | 36,375 | 36,616 | 기준과 동일 |
| 한 번 더 재실행 (42.4초) | 36,375 | 36,616 | 재실행 결과와 동일 |

재실행 후와 한 번 더 재실행한 후 모두 다음 지표가 0이었다. 위반 유형 복합 키 중복, 같은 노드 쌍·타입의 관계 중복, 조항·법령 문서 출처 불일치, 시드 위반 유형 덮어쓰기, 문서까지 추적되지 않는 Evidence, 문서 없는 청크, 청크 없는 조항, 필수 키 누락이 해당한다. 짝 조항은 32쌍, 고립 노드는 416개로 기준 DB와 같다.

`scripts.graph_load_snapshot.compare_snapshots`로 비교한 결과 `기준 ↔ 재실행`, `재실행 ↔ 한 번 더 재실행` 모두 문제 0건이다. DB 이름 필드만 비교용으로 같게 바꿨다. 로더 결과도 세 번 모두 `invalid_records=0`, `write_failed_rows=0`, `db_unmatched_rows=0`이었다. 제외 1,597행(키 누락 1,137, 연결 대상 누락 460)은 세 번 같았다.

증거 파일: [실행 기록](run_log.json), [기준](clean_full.json), [1차 종료 후](crash_after_kill1_node_phase.json), [2차 종료 후](crash_after_kill2_rel_phase.json), [재실행 후](crash_after_rerun.json), [한 번 더 재실행 후](crash_after_second_rerun.json).

## 이 시험이 보여 주는 것과 보여 주지 않는 것

- **보여 주는 것:** 로더는 모든 쓰기를 키 기준 `MERGE`로 하므로, 어디서 끊겨도 같은 명령을 다시 실행하면 끊기지 않은 결과와 같아진다. 끊긴 배치의 트랜잭션은 Neo4j가 되돌리므로 반만 쓰인 배치는 남지 않는다. 팀 Aura도 같은 로더 코드를 쓴다.
- **보여 주지 않는 것:** 로더가 끊긴 지점부터 자동으로 이어서 적재하지는 않는다. 처음부터 다시 실행한다. 끊긴 직후부터 재실행이 끝날 때까지 DB는 일부만 연결된 상태다(위 표의 1·2차 종료 행). 서비스 DB에서 이 상태를 피하려면 재적재를 서비스가 쉬는 시간에 하고, 끝난 뒤 스냅샷 비교로 확인해야 한다.
- Aura의 네트워크 지연, 요금제 한도, 수십만 행 규모의 처리 시간은 이 시험의 범위가 아니다.

## 재현

```powershell
# 로컬 Neo4j에서 빈 DB 두 개를 만들고(CREATE DATABASE recoveryclean / recoverycrash) 시드를 넣은 뒤
.venv/Scripts/python.exe -m scripts.load_violation_type_seed_to_neo4j --target local --database recoveryclean
.venv/Scripts/python.exe -m scripts.load_violation_type_seed_to_neo4j --target local --database recoverycrash
.venv/Scripts/python.exe docs/evidence/load_recovery_2026-12-11/run_recovery_test.py
```

스크립트는 이 폴더의 결과 JSON을 덮어쓴다. 제외 항목 상세는 Git 제외 경로 `output/extraction_core/recovery_*_rejects_20261211.jsonl`에 저장된다.
