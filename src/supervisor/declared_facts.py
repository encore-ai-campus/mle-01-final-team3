"""접수자가 적은 제품 정보 중 광고와 견줄 것만 판정 입력에 넣는다 (AGENT_DECLARED_FACTS, 기본 on — 2026-12-31 운영 결정. 끄려면 off).

- 대상: 원재료(mainIngredients), 실제 내용량(netWeight), 실제 소비기한(shelfLife)
- 광고가 그 내용을 말할 때만 넣는다. 모두 넣으면 정상 광고까지 위반으로 본다 (12-30 시험: 정상 46건 3회 130 → 118/138,
  필요한 것만 넣으면 127/138)
- 접수자가 적은 값이라 인정번호로 확인한 사실(productFacts)과 섞지 않고 declaredFacts에 따로 둔다.
  모델에 보낼 때만 합친다. 섞으면 "인정번호에 해당하는 증빙" 확인 안내가 사라진다
- 원재료 칸에는 일부만 적혀 있을 수 있다. 적힌 재료가 하나라는 것이 다른 재료가 없다는 확인은 아니다
"""
import os
import re

from .review_jobs import ReviewJob

# (이름표, 광고에 이 말이 있으면 넣는다). 광고 번호나 특정 제품에 맞춘 예외는 두지 않는다
_INGREDIENT_CLAIM = re.compile(r"국내산|국산|수입산|외국산|100\s*[%％]|오직|(?:으)?로만\s")
_NET_WEIGHT_CLAIM = re.compile(r"\d\s*(?:kg|g|mL|L)(?![A-Za-z당])", re.IGNORECASE)  # 100mL당 같은 비교 단위와 mg은 뺀다
# "단백질 20g", "100mL당 10g → 7g"의 g은 영양성분 함량이다. 제품 용량을 찾기 전에 지운다
_NUTRIENT_AMOUNT = re.compile(r"(?:단백질|탄수화물|(?<![가-힣])당류?|지방|식이섬유|콜라겐)\s*(?:함량)?\s*[은는이가을를]?\s*\d[\d.,]*\s*g"
                              r"|\d[\d.,]*\s*(?:g|mL)\s*당[^,.)]*", re.IGNORECASE)
_SHELF_LIFE_CLAIM = re.compile(r"소비기한|유통기한|제조일")


def declared_facts_on() -> bool:
    """설정하지 않으면 켠다(2026-12-31 운영 결정). off면 끈다."""
    return (os.environ.get("AGENT_DECLARED_FACTS") or "on").strip().lower() not in {"off", "0", "false", "no"}


def declared_facts(job: ReviewJob) -> list[str]:
    """판정 모델에 보낼 제품 정보 문장. 꺼져 있거나, 값이 없거나, 광고가 그 내용을 말하지 않으면 넣지 않는다."""
    if not declared_facts_on():
        return []
    candidates = (("원재료", ", ".join(job.main_ingredients), _INGREDIENT_CLAIM, job.text),
                  ("실제 내용량", job.net_weight, _NET_WEIGHT_CLAIM, _NUTRIENT_AMOUNT.sub(" ", job.text)),
                  ("실제 소비기한", job.shelf_life, _SHELF_LIFE_CLAIM, job.text))
    return [f"{label}: {value}" for label, value, claim, text in candidates if value and claim.search(text)]
