# react 평가 명령

예측 JSONL은 `id`와 `prediction`을 사용합니다. 추가 검색 필요 fixture의 보충 근거 복구율과 불필요 검색률을 계산합니다. mock-search 결과라 실제 검색 성능이 아닙니다.

```powershell
python scripts/cp07_evaluate_predictions.py --task react --mode proxy --reference-file answer_key/react.jsonl --prediction-file predictions.jsonl
```

`scripts/cp07_evaluate_predictions.py`는 로컬 Python 평가기입니다. 이 ZIP 패키징 과정에서는 모델 평가를 실행하지 않았으며, 성능 값을 만들지 않았습니다.
