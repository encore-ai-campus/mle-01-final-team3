# search 평가 명령

예측 JSONL은 `id`와 `prediction`을 사용합니다. Hit@K는 상위 K 근거에 필수 evidence ID가 하나 이상 포함된 행 비율입니다. AI_VERIFIED 기준 proxy입니다.

```powershell
python scripts/cp07_evaluate_predictions.py --task search --mode proxy --reference-file answer_key/search.jsonl --prediction-file predictions.jsonl --k 10
```

`scripts/cp07_evaluate_predictions.py`는 로컬 Python 평가기입니다. 이 ZIP 패키징 과정에서는 모델 평가를 실행하지 않았으며, 성능 값을 만들지 않았습니다.
