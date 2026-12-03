# 법령 근거 검색 79건 실험 러너

색인과 청크를 수정하지 않고 동일한 승인 표본 및 색인에서 검색 단계만 비교한다. 현재 저장소에는 승인된 학습 61건과 검증·시험 7건만 확인된다. `--expected-rows` 기본값은 79이며 건수나 ID 중복이 다르면 검색 전에 중단한다. 확보된 68건의 네 단계 실측은 [최종 실험 보고서](./legal_recall_68_four_steps_2026-12-03.md)를 참고한다.

```powershell
.venv/Scripts/python.exe -m scripts.experiment_legal_recall `
  --index-version <받은_색인_버전> `
  --index-root <색인_디렉터리> `
  --input data/data_evaluation/model_train_candidates_v1.jsonl `
  --input <나머지_승인_표본.jsonl> `
  --tokenizer <판정_모델_토크나이저_디렉터리> `
  --out tmp/annex1_recall/experiment_79.json
```

`--tokenizer`를 생략하면 토큰 초과는 미측정으로 명시된다. 토큰 측정은 운영 `model_messages` 프롬프트의 토큰 수와 출력 예약 512개를 합산해 4096개와 비교한다. 실제 판정 모델을 호출하지 않는다.

`baseline_v7_1`은 현재 질의 규칙·기본 RRF·예약 3칸이다. `scope_only`는 광고 문구에서 만든 추가 가설만 적용한다. `rrf_weight_0_5`는 그 가설의 RRF 기여만 절반으로 한다. `replace_3`과 `preserve_2`·`preserve_4`는 후보 보존 효과를 각각 확인한다. `narrow_heads`는 질병명·경쟁사 비방·정량 비교처럼 좁은 가설의 상위 후보를 판정 행 예약에 먼저 제공한다. `exception_slot`은 명시적 영양성분 기능 문구가 있을 때 코드가 없는 예외 행을 기존 코드 집합을 보존하며 넣는다. `narrow_plus_exception`은 두 방법의 결합이다. `penalty_demoted`는 원 질의에서 처분·과태료 관련 행을 뒤로 보낸다. 모든 변형은 표본별 원 질의 후보와 전용 판정 행 후보를 한 번 검색해 공유한다. Neo4j 관계 확장은 이 단계에서 꺼 둔다.

`guard_applicability`는 R012의 건강기능식품 제외 조건만, `guard_r012_signal`은 여기에 광고 문구의 기능성 주장 신호까지 적용한다. `guard_all`은 모든 판정 행에 검색 강도 제한을 추가한다. [68건 실측](./legal_candidate_guard_68_result_2026-12-03.md)에서는 `guard_r012_signal`만 채택 후보로 남았다.

결과 JSON의 각 실험에는 부적합 코드 뒷받침, 정답 법령 행 반환, 기준선 성공 손실, 새 성공, 정답 코드가 3이 아닌 표본의 R012 반환, 처분 행 점유, 토큰 초과 및 미측정 목록이 있다. `diagnostics.gold_stage_ranks`에는 정답 행의 원 질의·판정 집합 원 질의·확장 질의·융합·최종 순위가 기록된다. 정답 코드와 `evidenceIds`는 검색이 끝난 후 진단·채점에만 읽고 질의 생성에는 전달하지 않는다. 색인 버전, 색인 메타데이터, 입력 해시를 결과에 남긴다.

채택 전에는 기준선 수치가 기존 v7.1 기록(26/55, 정답 행 23/74)과 일치하는지 먼저 확인한다. 입력 승인 상태, 색인 버전, 날짜 정책 또는 예시 설정이 다르면 수치를 직접 비교하지 않는다. 새로운 가설의 정규식은 검색 후보를 찾기 위한 실험용이며 위반 판정 규칙이 아니다.
