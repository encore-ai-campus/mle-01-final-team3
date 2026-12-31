"""근거별 위반 유형 코드 후보(allowedCodes)를 Agent가 인용 조항으로 계산한다.

검색기 응답(벡터 검색 설계서 v0.2 §11)에는 코드 후보가 없다. 모델은 인용한 법령의 allowedCodes 중에서만
코드를 고를 수 있으므로(fixed_review._report), Agent가 아래 규칙으로 붙인다.

- 「식품 등의 표시ㆍ광고에 관한 법률」 제8조제1항 제N호 → 별표 1 제N호의 코드 전부(N 또는 N-가 …). 제9·10호는 법8-1-N
- 같은 법 시행령 별표 1의 행 청크 → 청크 ID별 코드 표(data/agent_contract/annex1_violation_codes.json)
  표는 `python -m fvsrc.supervisor.build_annex1_code_map`으로 청크 파일에서 만든다.
- 그 밖(제8조 제1항 자체, 다른 법령, 고시·해설서·사례) → []. 코드 근거로 쓰지 않는다.
"""

import json
import re
from pathlib import Path

# 백엔드 app/reviews/codes.py의 VIOLATION_CODES와 같아야 한다 (tests/test_agent_retrieval_evidence.py가 대조)
VIOLATION_CODES: tuple[str, ...] = (
    "1-가", "1-나", "1-다", "1-라", "2-가", "2-나", "2-다", "2-라",
    "3", "4-가", "4-나", "4-다", "4-라", "4-마",
    "5-가", "5-나", "5-다", "5-라", "5-마", "5-바", "5-사", "5-아", "5-자", "5-차", "5-카",
    "6", "7-가", "7-나", "8", "법8-1-9", "법8-1-10",
)

ANNEX1_CODE_MAP = Path(__file__).resolve().parents[2] / "data" / "agent_contract" / "annex1_violation_codes.json"
FOOD_AD_ACT = "식품등의표시광고에관한법률"
_ACT_ITEM = re.compile(r"^제8조\s*제1항\s*제(\d+)호$")  # "제8조 제1항 제3호", "제8조제1항제3호"


def normalize_title(title: str | None) -> str:
    """띄어쓰기와 가운뎃점(ㆍ·・) 차이를 없앤다."""
    return re.sub(r"[\s·ㆍ・]", "", title or "")


def is_food_ad_act(title: str | None) -> bool:
    """법률 본문만. 시행령·시행규칙은 제외한다."""
    norm = normalize_title(title)
    return norm.startswith(FOOD_AD_ACT) and not norm[len(FOOD_AD_ACT):].startswith("시행")


def item_codes(item: int) -> list[str]:
    """법 제8조제1항 제N호에 해당하는 코드. 별표 1은 제1~8호를 나누고, 제9·10호는 법 조항 코드다."""
    if item in (9, 10):
        return [f"법8-1-{item}"]
    return [code for code in VIOLATION_CODES if code == str(item) or code.startswith(f"{item}-")]


def load_annex1_codes(path: Path = ANNEX1_CODE_MAP) -> dict[str, list[str]]:
    """별표 1 청크 ID → 코드. 표가 아직 없으면 빈 dict (별표 1 청크는 코드 근거로 쓰이지 않는다)."""
    if not path.exists():
        return {}
    return {row["chunkId"]: row["codes"] for row in json.loads(path.read_text(encoding="utf-8"))["rows"]}


def allowed_codes(document_title: str | None, citation: str | None, chunk_id: str,
                  annex1_codes: dict[str, list[str]]) -> list[str]:
    if chunk_id in annex1_codes:
        return list(annex1_codes[chunk_id])
    if is_food_ad_act(document_title) and citation:
        match = _ACT_ITEM.match(citation.strip())
        if match:
            return item_codes(int(match.group(1)))
    return []
