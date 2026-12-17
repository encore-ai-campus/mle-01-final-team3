# 고립 노드 2차 범위 판정 및 DB 반영 (2026-12-14)

## 판정 범위

[1차 판정표](orphan_decision_worklist_2026-12-14.csv)의 `HOLD` 218개를 원문 청크 65개·문서 9개 단위로 다시 대조했다. [2차 판정표](orphan_decision_worklist_second_pass_2026-12-14.csv)는 1차 파일을 보존하고 별도로 생성했다. 판정 규칙은 [`resolve_orphan_hold.py`](../../scripts/resolve_orphan_hold.py)에 기록했다. 이 판정은 **현재 광고 심의 그래프의 적재 범위와 출처별 독립 노드 보존 이유**에 관한 AI 2차 검토이며, 법적 위반 여부의 최종 판단이나 사람 검수 서명은 아니다.

| 구분 | 1차 | 2차 |
| --- | ---: | ---: |
| `ALLOW` | 37 | 157 |
| `EXCLUDE` | 161 | 259 |
| `HOLD` | 218 | 0 |

2차에서 `ALLOW`로 옮긴 120개는 출처가 확인된 광고 문구 후보와 제품 매핑이 없는 식품 원료·성분 참조다. 법적 위반 코드가 확정됐다는 뜻이 아니며 이 노드들은 단독으로 확정 위반 근거가 되지 않는다. `EXCLUDE`로 옮긴 98개는 의무 안내·분류명·문구 조각, 공식 식별자가 없는 제품·사례, 제재 기준표의 일반 처분명 또는 개별 처분 기록으로 식별되지 않는 안내서의 익명 예시다. 원문 `Document`·`Chunk`는 유지한다.

공식 코드가 없는 후보 관계 13개 중 광고 문구 노드 10개는 원문 표현 후보로만 `ALLOW`하고 **코드 관계를 확정하지 않았다**. 처분명 노드 3개는 개별 처분 기록으로 식별되지 않아 `EXCLUDE`했다. 2차 판정표로 건식 적재했을 때 이 3개의 미확정 후보 관계도 제외됐다. 나머지 10개의 코드 없는 후보 관계는 기존과 같이 확정 관계로 적재되지 않는다. 이 조치는 공식 코드 자체를 새로 확정한 것이 아니다.

## 반영 및 재검증

고정 입력 `legal.jsonl`·`structured.jsonl`·`llm.jsonl`의 건식 적재 결과는 `records=14964`, `excluded_entity=259`, `excluded_candidate_relationship=3`, `invalid_records=0`, `write_failed_rows=0`, `db_unmatched_rows=0`이었다. 원본 추출 파일은 변경하지 않았다. 재적재 시 `--entity-exclusions docs/evidence/orphan_decision_worklist_second_pass_2026-12-14.csv`를 지정해야 제외 결정이 유지된다.

로컬 `core`와 팀 Aura `9ce17d97`에서 대상 259개가 로더 생성 고립 노드이며 판정표의 키·라벨과 모두 일치하는지 확인했다. 다른 실행 중 트랜잭션이 보이지 않을 때 각각 속성을 `output/orphan_backups/core_apply_2026-12-14.json`, `output/orphan_backups/aura_apply_2026-12-14.json`에 저장하고, 조건부 단일 트랜잭션으로 각 259개를 정리했다. 전체 재적재는 하지 않았다.

| DB | 정리 전 고립 | 정리된 고립 | 정리 후 고립 | 2차 `ALLOW` 목록 밖 |
| --- | ---: | ---: | ---: | ---: |
| 로컬 `core` | 416 | 259 | 157 | 0 |
| 팀 Aura `9ce17d97` | 416 | 259 | 157 | 0 |

재검증 원자료: [로컬](orphan_core_second_pass_postcheck_2026-12-14.json), [Aura](orphan_aura_second_pass_postcheck_2026-12-14.json). 두 DB의 남은 157개 키는 2차 `ALLOW` 키와 정확히 일치한다. `HOLD`는 판정표에서 0개다. 사람 검수자의 승인란과 법적 코드 정답은 이 기술 대조로 대체하지 않는다.

## 사람 승인 (2026-12-14)

사용자(`als00als`)가 2차 판정표의 `ALLOW` 157개(허용 규칙 5종: 공식 원료 마스터 36, 원문 원료 54, 광고 문구 후보 56, 위반 코드 미확정 광고 문구 10, 허용 문구 1)를 모두 승인했다. 판정표에 `human_approval`·`approved_by`·`approved_at` 열을 추가해 기록했으며, AI 판정자 기록(`reviewer`·`reviewed_at`)은 그대로 두었다. `EXCLUDE` 259개는 이미 DB에서 정리됐고 이번 승인 대상이 아니다.

이로써 체크리스트 4번 “고립 노드 허용 목록 대조”는 로컬 `core`·Aura 모두 `HOLD 0`, 허용 목록 밖 고립 노드 0, 허용 규칙 사람 승인 완료 상태다. `ALLOW` 승인은 독립 노드로 보존한다는 결정이며, 개체 내용이나 법적 판단의 진실성을 확정하는 것은 아니다.
