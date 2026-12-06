# judge_validation 평가 명령

예측 JSONL은 `id`와 `prediction`을 사용합니다. 오탐률·미탐률은 UNSUITABLE을 양성으로 계산하고, 세부 코드 정확도는 부적합 행의 코드 집합 완전 일치율입니다. AI_VERIFIED 결과는 proxy입니다.

```powershell
python scripts/cp07_evaluate_predictions.py --task judge --mode proxy --reference-file answer_key/judge_ai_validation.jsonl --prediction-file predictions.jsonl
python scripts/cp07_evaluate_predictions.py --task judge --mode approved-baseline --reference-file answer_key/judge_baseline_validation.jsonl --prediction-file predictions.jsonl
```

`scripts/cp07_evaluate_predictions.py`는 로컬 Python 평가기입니다. 이 ZIP 패키징 과정에서는 모델 평가를 실행하지 않았으며, 성능 값을 만들지 않았습니다.
