# 원료 개체 식별 AI 검토 파일 v1

[`ai_review_blind_v1.jsonl`](./ai_review_blind_v1.jsonl)은 실제 건강기능식품 제품 300건에서 나온 원재료 3,170건 중 200건을 층화 추출한 검토용 파일이다. 표본 추출 수량·난수 시드·입력 해시는 [`sampling_manifest_v1.json`](./sampling_manifest_v1.json)에 기록했다. 층화에 사용한 로더의 개별 판정·규칙·선택 마스터는 검토 파일에 넣지 않았다.

## AI 1차 판정

각 JSONL 행의 `ai_draft`만 채운다. `candidate_masters`는 이름·이명·인정번호로 넓게 검색한 **참고 목록**이며 완전한 후보 목록이 아니다. 후보가 없거나 모두 틀려 보이면 원료 마스터의 원천 청크를 추가로 검색한다. 기존 매핑 보고서의 `status`, `rule`, `masters`를 보지 않는다.

- `MATCH`: 동일한 표준 원료가 확인되면 `master_id`를 채우고 제품 원천 청크와 마스터 청크를 `evidence_chunk_ids`에 기록한다. 공식 인정번호, 원료의 종류와 표기 차이를 확인한다.
- `NO_MATCH`: 원료 마스터를 충분히 검색했지만 동일한 원료가 없는 경우. 후보 목록만 비었다는 이유로 선택하지 않는다.
- `UNRESOLVED`: 이름 중복, 인정번호 충돌, 원문 부족 등으로 확정할 수 없는 경우. 판단을 막는 이유를 적는다.

`reason`에는 출처에 근거한 한두 문장을 적고 `confidence`는 `high`, `medium`, `low` 중 하나를 사용한다. 후보의 순서는 의미가 없다. 이름이 유사하다는 이유만으로 다른 인정 원료를 합치지 않는다.

## 사람 검수와 채점

AI 초안은 정답이 아니다. 검토자는 원천을 확인하고 별도의 `human_review`를 채운다. 가능한 한 AI가 놓친 후보도 확인한다. 확정 전에는 정밀도·재현율을 발표하지 않는다. 검수 완료 후에만 원본 매핑 보고서의 예측과 대조한다. 잘못된 연결은 FP와 FN을 모두 발생시키며, `UNRESOLVED`는 별도 집계한다. 이 표본은 규칙·보류 유형을 의도적으로 과대표집했으므로 전체 3,170건 성능을 추정할 때는 매니페스트의 층별 모집단·표본 수로 가중한다.

재현 명령:

```powershell
.venv/Scripts/python.exe -m scripts.prepare_ingredient_er_review --report data/data_evaluation/load_runs/ingredient_er_mapping_300_20261204.jsonl --product-input output/extraction_core/ingredient_er_products_300_20261204.jsonl --output data/data_evaluation/ingredient_er/ai_review_blind_v1.jsonl --manifest data/data_evaluation/ingredient_er/sampling_manifest_v1.json
```

`--product-input`은 Git 제외 경로의 실제 추출 입력이다. 없으면 `scripts.build_ingredient_er_sample`로 같은 원천 300건을 재생성한다.

## AI 초안 실행과 잠정 채점

[`scripts.label_ingredient_er_ai`](../../../scripts/label_ingredient_er_ai.py)는 외부 API에 사례 ID, 원료 원문명·역할, 후보 마스터의 대표명·이명·인정번호만 전송한다. 제품명과 내부 제품·원료·청크 ID는 보내지 않으며 후보 `C1`~`C8`은 로컬에서 실제 ID로 되돌린다. `--execute` 없이는 API를 호출하지 않는다. 외부 전송에는 사용자의 명시적 승인이 필요하다.

```powershell
.venv/Scripts/python.exe -m scripts.label_ingredient_er_ai --review data/data_evaluation/ingredient_er/ai_review_blind_v1.jsonl --output data/data_evaluation/ingredient_er/ai_review_draft_v1.jsonl --progress output/extraction_core/ingredient_er_ai_progress.json --execute
.venv/Scripts/python.exe -m scripts.score_ingredient_er_ai --report data/data_evaluation/load_runs/ingredient_er_mapping_300_20261204.jsonl --review data/data_evaluation/ingredient_er/ai_review_draft_v1.jsonl --manifest data/data_evaluation/ingredient_er/sampling_manifest_v1.json --output data/data_evaluation/ingredient_er/ai_score_v1.json
```

AI 초안과 원천 표기를 비교한 점수는 **잠정 AI 판정 기준**이며 사람 검수 정답셋의 정밀도·재현율로 표시하지 않는다. `UNRESOLVED`는 점수에서 제외하고 층별 건수를 공개한다.

2026-12-04 AI 초안과 원천 대조 결과는 [잠정평가 보고서](../../../docs/지식그래프/원료_ER_AI_잠정평가_2026-12-04.md)를 참고한다.
