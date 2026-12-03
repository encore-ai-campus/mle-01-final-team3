"""Bounded legal-recall hypotheses derived from ad copy, never verdicts.

Keep claim.text/offsets untouched. These queries only retrieve original chunks
from the same index with the same date policy and filters. No clause IDs,
evaluation labels or product facts are inserted into the search results.
"""
from dataclasses import dataclass
import re

STRATEGY_VERSION = "ad-copy-legal-v7.1"


@dataclass(frozen=True)
class LegalQuery:
    rule: str
    text: str


_FUNCTION = re.compile(
    r"건강기능식품|기능성|면역|피로|혈당|혈압|콜레스테롤|항산화|기억력|"
    r"장건강|체중감량|다이어트|관절건강|눈건강|간건강"
)
_INGREDIENT = re.compile(r"원재료|원료|성분")
_EFFECT = re.compile(r"효능|효과")
_DISEASE = re.compile(r"(?:치매|당뇨|고혈압|관절염|암|질병).{0,12}(?:예방|치료|완치)|질병예방|질병치료")
_ADDITIVE_ABSENCE = re.compile(r"무첨가|무보존료|무색소|보존료(?:없음|제로|0)|첨가물(?:없음|제로|0)")
# 합의 범위: '최초'와 '1위'만. 최고·유일·넘버원·다른 순위(2위, 11위)는 맛 표현 등과 겹쳐 제외한다.
_COMPARISON = re.compile(r"최초|(?<!\d)1위")


def legal_queries(text: str, product_category: str) -> list[LegalQuery]:
    """At most two search hypotheses; ordinary taste/texture copy adds none.

    A match is not proof of a violation (negation and permitted exceptions still
    need downstream review). HFF functionality alone does not imply confusion.
    """
    compact = re.sub(r"\s+", "", text)
    queries = []
    if _INGREDIENT.search(compact) and _EFFECT.search(compact):
        queries.append(LegalQuery("ingredient_effect_confusion",
            "원재료 성분의 효능 효과를 해당 식품 제품의 효능 효과로 오인 혼동 표시 광고"))
    if _DISEASE.search(compact):
        queries.append(LegalQuery("disease_claim",
            "질병의 예방 치료에 효능 효과가 있는 것으로 인식할 우려 표시 광고"))
    if product_category in {"GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"} and _FUNCTION.search(compact):
        queries.append(LegalQuery("functional_food_confusion",
            "건강기능식품이 아닌 것을 건강기능식품으로 인식할 우려 기능성 표시 광고"))
    if _ADDITIVE_ABSENCE.search(compact):
        queries.append(LegalQuery("additive_absence",
            "소비자를 기만하는 식품첨가물이 함유되지 않았다는 내용 강조 표시 광고 금지된 식품첨가물"))
    if _COMPARISON.search(compact):
        queries.append(LegalQuery("comparison_superiority",
            "객관적인 근거 없이 다른 제품과 부당하게 비교 비교대상 비교기준이 명확하지 않은 표시 광고"))
    return queries[:2]
