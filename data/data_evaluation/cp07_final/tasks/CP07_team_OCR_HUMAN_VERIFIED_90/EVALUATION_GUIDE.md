# ocr 평가 명령

예측 JSONL은 `id`와 `prediction`을 사용합니다. CER은 사람 확인 전사와 예측 문자열의 문자 편집거리/정답 길이입니다. 주 집계 89행만 사용하며 diagnostic 입력 1행은 별도 표시합니다.

```powershell
python scripts/cp07_evaluate_predictions.py --task ocr --mode ocr-source --reference-file answer_key/ocr_accuracy.jsonl --prediction-file predictions_ocr.jsonl --id-field task_id
```

`scripts/cp07_evaluate_predictions.py`는 로컬 Python 평가기입니다. 이 ZIP 패키징 과정에서는 모델 평가를 실행하지 않았으며, 성능 값을 만들지 않았습니다.
