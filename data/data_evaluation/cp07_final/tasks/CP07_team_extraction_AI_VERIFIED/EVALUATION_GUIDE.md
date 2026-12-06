# ner_re 평가 명령

예측 JSONL은 `id`와 `prediction`을 사용합니다. entity span과 relationship 객체의 exact micro precision/recall/F1을 계산합니다. 합성 입력과 AI 기준 proxy입니다.

```powershell
python scripts/cp07_evaluate_predictions.py --task extraction --mode proxy --reference-file answer_key/ner_re.jsonl --prediction-file predictions.jsonl
```

`scripts/cp07_evaluate_predictions.py`는 로컬 Python 평가기입니다. 이 ZIP 패키징 과정에서는 모델 평가를 실행하지 않았으며, 성능 값을 만들지 않았습니다.
