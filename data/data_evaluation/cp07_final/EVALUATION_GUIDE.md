# 평가 경로 안내

아래 개발 평가 명령은 해당 `task_zips/` 과제 ZIP을 별도 작업 폴더에 풀고, 그 폴더를 현재 위치로 한 뒤 실행합니다. 고정 Test 평가 명령과 제한은 중첩된 `test_only/CP07_FINAL_TEST_ONLY.zip`의 `EVALUATION_GUIDE.md`에 있습니다.

# 개발용 오프라인 평가 안내

`scripts/cp07_evaluate_predictions.py`는 표준 라이브러리만 사용하고 외부 연결을 하지 않습니다. 성능 실행 예시이며 본 패키징 작업에서 예측이나 성능값을 생성하지 않았습니다. 예측 JSONL은 `id`와 `prediction`을 사용하고 OCR은 중복될 수 있는 `case_id` 대신 고유 `task_id`로 연결합니다.

```powershell
python scripts/cp07_evaluate_predictions.py --task judge --mode approved-baseline --reference-file answer_key/judge_baseline_train.jsonl --prediction-file predictions.jsonl
python scripts/cp07_evaluate_predictions.py --task judge --mode proxy --reference-file answer_key/judge_ai_train.jsonl --prediction-file predictions.jsonl
python scripts/cp07_evaluate_predictions.py --task judge --mode proxy --reference-file answer_key/judge_ai_validation.jsonl --prediction-file predictions.jsonl
python scripts/cp07_evaluate_predictions.py --task search --mode proxy --reference-file answer_key/search.jsonl --prediction-file predictions.jsonl --k 10
python scripts/cp07_evaluate_predictions.py --task react --mode proxy --reference-file answer_key/react.jsonl --prediction-file predictions.jsonl
python scripts/cp07_evaluate_predictions.py --task extraction --mode proxy --reference-file answer_key/ner_re.jsonl --prediction-file predictions.jsonl
python scripts/cp07_evaluate_predictions.py --task ocr --mode ocr-source --reference-file answer_key/ocr_accuracy.jsonl --prediction-file predictions_ocr.jsonl --id-field task_id
```

Judge는 `UNSUITABLE` 양성 오탐률·미탐률과 부적합 행 세부 코드 집합 정확도를 계산합니다. Search는 필수 근거 ID 하나 이상이 상위 K에 있으면 Hit@K입니다. ReAct는 검색이 필요한 fixture의 보충 근거 복구율과 불필요 검색률을 계산합니다. NER/RE는 entity span 및 relationship 객체 exact micro precision/recall/F1을 계산합니다. OCR CER은 사람 전사 `reference_transcription`과 예측 문자열의 문자 편집거리/정답 길이입니다. 이 중 AI_VERIFIED 지표는 모두 proxy 비교이며 최종 Test 점수가 아닙니다.

OCR 주 지표 파일은 89행입니다. `answer_key/ocr_diagnostic.jsonl` 1행은 AI 보조 진단 결과이며 주 집계에 합치지 마십시오. GOLD 평가는 별도 최종 Test ZIP의 평가 스크립트만 사용하십시오.
