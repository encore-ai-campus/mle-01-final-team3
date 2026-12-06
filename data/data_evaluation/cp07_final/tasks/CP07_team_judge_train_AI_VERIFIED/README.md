# CP07 judge_train 단독 과제 데이터

이 ZIP은 독립 사용용 judge_train 자료 302행입니다. 이 중 CP06-3 AI_VERIFIED는 242행이며, 기존 승인 Judge 기준선 60행을 포함합니다. 사용자 승인 개발 목적: training, fine_tuning. 원본 아카이브 이름은 `CP07_provisional_judge_train_AI_VERIFIED.zip`이고, 행별 SHA-256·입력 SHA-256 및 기존 상태는 `development_authorizations/DEVELOPMENT_USE_APPROVALS.jsonl`에 기록했습니다. 원래 검수·GOLD·운영 상태를 바꾸지 않았습니다.

모델 입력 파일:
- `data/judge/train_input.jsonl`
- `data/judge/baseline_train_input.jsonl`

답안 파일(모델 입력으로 보내지 말 것):
- `answer_key/judge_ai_train.jsonl`
- `answer_key/judge_baseline_train.jsonl`

실행 전 `MANIFEST.json`과 `SHA256SUMS.txt`를 확인한 뒤 `AI_GUIDE.md`, `SCHEMA_REFERENCE.json`, `EVALUATION_GUIDE.md`를 따르십시오. 고정 Test는 이 ZIP에 없습니다. 보호 Test를 학습·프롬프트 튜닝·외부 AI/API에 전송하지 마십시오.
