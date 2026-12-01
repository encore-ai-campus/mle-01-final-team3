# 고정 근거 평가 테스트 데이터

`evaluation_text_chunks.jsonl`은 `test_evaluation_fixed_review.py`의 Q01~Q05,
L01~L10이 실제 참조하는 청크 8건이다. 2026-12-01 로컬 원본
`data/data_chunking/text_chunks.jsonl`에서 해당 행을 필드 수정 없이 추출했다.
전체 원본은 Git에 포함하지 않으며 테스트는 항상 이 fixture를 사용한다.
CI에서 Google Drive 다운로드나 전체 청크 생성은 필요 없다.

- 법령 6건: `7d237411cc7cb62e:A008:P001:I003`,
  `426e03491e10c123:B001:R012`, `R025`, `R026`, `R034`, `R037`
- 참고 사례 2건: `fc1959b68d6d1e90:PG026:S0064`,
  `e25157ee2a78cbf1:R005006`

평가셋이나 `snapshot_for()`의 근거 선택을 변경하면 필요한 청크를 원본에서
다시 추출한다. 기존 fixture의 ID 목록으로 같은 행을 갱신하려면 저장소 루트에서
다음을 실행한다(로컬에 전체 원본이 있어야 한다).

```python
import json
from pathlib import Path

fixture = Path("src/backend/tests/fixtures/evaluation_text_chunks.jsonl")
ids = {json.loads(line)["chunk_id"] for line in fixture.read_text(encoding="utf-8").splitlines()}
with Path("data/data_chunking/text_chunks.jsonl").open(encoding="utf-8") as source:
    rows = [row for line in source if (row := json.loads(line))["chunk_id"] in ids]
assert len(rows) == len(ids)
fixture.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
```

실행: `src/backend`에서 `python -m pytest tests/test_evaluation_fixed_review.py -q`.
PostgreSQL 전용 테스트 DB 설정은 기존 테스트와 같다. 이 데이터는 고정 근거의
저장·조회 연동용이며 검색 품질이나 모델 정확도를 평가하는 정답셋이 아니다.
