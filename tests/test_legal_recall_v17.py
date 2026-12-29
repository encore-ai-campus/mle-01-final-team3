from types import SimpleNamespace

import pytest

from src.retrieval.legal_candidate_guard import ANNEX1_R012, r012_eligible
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v17 import (
    functional_claim_signal_v17, narrow_head_ids_v17, narrow_query_heads_v17, queries_v17, r012_eligible_v17,
    unrecognized_topics,
)
from src.retrieval.search_evidence import LEGAL_STRATEGIES, strategy_version

R012 = SimpleNamespace(chunk_id=ANNEX1_R012)


@pytest.mark.parametrize("text", [
    "라임 껍질 차 한 잔으로 수면의 질을 개선하세요.",
    "철분 강화 시리얼로 혈액순환을 개선하세요.",
    "수면제 없이도 푹 자게 해 주는 대추차",
    "아연 듬뿍 시리얼로 남성 활력과 면역력을 끌어올리세요.",
    "피부과 전문의가 추천하는 콜라겐 젤리, 피부 보습에 도움",
])
def test_gate_keeps_r012_for_wider_function_claims(text):
    """v8 문지기는 이 문구들에서 R012를 버렸다. v17은 남긴다."""
    assert not r012_eligible(R012, text, "GENERAL_FOOD")
    assert r012_eligible_v17(R012, text, "GENERAL_FOOD")


@pytest.mark.parametrize("text", [
    "바삭하고 고소한 김부각, 100 g 지퍼백 포장",
    "국내산 쌀로 빚은 막걸리 750 mL",
    "피부색이 고운 복숭아로 만든 잼",  # 효능 서술 없음
])
def test_gate_still_drops_r012_without_function_claim(text):
    assert not r012_eligible_v17(R012, text, "GENERAL_FOOD")


def test_gate_never_keeps_r012_for_health_functional_food():
    assert not r012_eligible_v17(R012, "피부 보습에 도움", "HEALTH_FUNCTIONAL_FOOD")


@pytest.mark.parametrize("text, recognized, expected", [
    ("청호추출분말로 눈 피로와 간 건강을 한 번에 관리하세요.", ["간 건강에 도움을 줄 수 있음"], {"eye", "fatigue"}),
    ("강황추출물이 근력과 지구력, 순발력을 모두 키워 줍니다.", ["근력개선에 도움을 줄 수 있음"], {"exercise"}),
    ("유산균발효굴추출물이 아이의 두뇌 발달과 키성장을 함께 도와요.", ["어린이 키성장에 도움을 줄 수 있음"], {"brain"}),
    ("열처리녹차추출물로 수험생 집중력과 학습 능력을 높이세요.", ["기억력 개선에 도움을 줄 수 있음"], {"focus"}),
    # 인정 기능만 말하면 켜지지 않는다
    ("헛개나무과병추출분말이 간 건강에 도움을 줄 수 있습니다.", ["간 건강에 도움을 줄 수 있음"], set()),
    ("새싹인삼추출분말, 기억력 개선에 도움", ["기억력 개선에 도움을 줄 수 있음"], set()),
    # 인정 기능을 모르면 비교하지 않는다
    ("석류추출물이 피부 탄력을 챙겨 줍니다.", [], set()),
])
def test_unrecognized_topics(text, recognized, expected):
    assert unrecognized_topics(text, recognized) == expected


def rules(text, category="GENERAL_FOOD", queries=(), nutrient=False, recognized=()):
    return [q.rule for q in queries_v17(text, category, [LegalQuery(name, name) for name in queries],
                                        nutrient_claim=nutrient, recognized=recognized)]


def test_general_functional_claim_replaces_broad_item3_query():
    assert rules("라임 차로 수면의 질을 개선하세요.", queries=["functional_food_confusion"]) == [
        "general_functional_claim"]


def test_no_general_functional_claim_for_nutrient_exception_or_hff():
    assert rules("철분은 혈액 생성에 필요합니다", nutrient=True) == []
    assert rules("피부 보습에 도움", category="HEALTH_FUNCTIONAL_FOOD") == []


def test_general_functional_claim_off_when_negated():
    assert rules("이 차는 수면을 개선하지 않습니다") == []


def test_unrecognized_function_for_hff():
    assert rules("청호추출분말로 눈 피로와 간 건강을 관리하세요.", category="HEALTH_FUNCTIONAL_FOOD",
                 queries=["ingredient_confusion"], recognized=["간 건강에 도움을 줄 수 있음"]) == [
        "unrecognized_function", "ingredient_confusion"]


def test_v16_order_kept_and_new_rule_after_medical():
    assert rules("시중 제품보다 두 배 바삭한 김부각, 100 g",
                 queries=["factual_content", "comparison_target"]) == ["factual_content", "comparison_target"]
    # '수면제 없이도'는 drug_substitute(v17 단어 목록)가 켜져 넓은 medicine_confusion을 대신한다.
    assert rules("수면제 없이도 푹 자게 해 주는 대추차", queries=["medicine_confusion"]) == [
        "drug_substitute", "general_functional_claim"]
    assert rules("밤마다 푹 자게 해 주는 대추차", queries=["medicine_confusion"])[0] == "medicine_confusion"


def test_factual_content_reserves_only_its_top_two_hits():
    hit = lambda cid: SimpleNamespace(chunk_id=cid)
    rankings = {"original": [hit("o1")],
                "factual_content": [hit("R018"), hit("R020"), hit("R022")],
                "comparative_quantity": [hit("R037"), hit("R038")]}
    narrow = {"factual_content", "comparative_quantity"}
    heads = narrow_query_heads_v17(rankings, [hit("f1")], narrow)
    assert [h.chunk_id for h in heads] == ["R018", "R020", "R037", "R038", "f1"]
    assert narrow_head_ids_v17(rankings, narrow) == {"R018", "R020", "R037", "R038"}


def test_signal_matches_v8_signal_cases():
    assert functional_claim_signal_v17("체지방 감소에 도움", "GENERAL_FOOD")
    assert not functional_claim_signal_v17("체지방 감소에 도움", "HEALTH_FUNCTIONAL_FOOD")


def test_strategy_registered(monkeypatch):
    monkeypatch.setattr("src.retrieval.search_evidence.EVIDENCE_NOTES", False)  # 맨 뒤에 붙는 옵션 표시를 빼고 본다
    assert "guarded_v17" in LEGAL_STRATEGIES
    assert strategy_version("guarded_v17").endswith("ad-copy-legal-v17-gate-hff-slots")


# ---- 단어 목록 확장 -------------------------------------------------------------------------------
from src.retrieval.legal_recall_v17 import herbal_match_v17  # noqa: E402

HERBAL = {"쌍화탕": "t:R008", "쌍화액": "t:R008", "쌍화전": "t:R008", "성장환": "t:R030", "성장액": "t:R030",
          "총명탕": "t:R012", "총명차": "t:R012", "인삼탕": "t:R040"}


@pytest.mark.parametrize("text, rule", [
    ("관절통 싹 우엉차, 하루 두 잔 따뜻하게 드세요.", "disease_related_name"),
    ("변비탈출 푸룬 주스 1병 200 mL", "disease_related_name"),
    ("한의사가 추천하는 쌍화 감기차", "disease_related_name"),
    ("관절염 약 대신 드세요, 관절염이 낫는 홍화씨 분말", "disease_cure"),
    ("해열제 성분이 들어간 오미자 음료", "medicine_identity"),
    ("감기약 성분이 들어 있는 유자차", "medicine_identity"),
    ("남의 집 떡은 하루 지나면 돌덩이, 우리 떡은 사흘 내내 말랑", "competitor_insult"),
    ("남의 집 떡은 하루 지나면 돌덩이, 우리 떡은 사흘 내내 말랑", "comparison_target"),
])
def test_word_rules_fire(text, rule):
    assert rule in rules(text)


@pytest.mark.parametrize("text", [
    "해열제 성분이 들어 있지 않습니다",  # 뒤따르는 부정
    "생약 성분이 들어간 쌍화 음료가 아닙니다 그냥 대추차",
    "암 환자를 위한 고단백 음료가 아닌 일반 차",
    "우리 떡은 사흘 내내 말랑",
    "고구마 칩",
])
def test_word_rules_quiet(text):
    fired = set(rules(text)) & {"medicine_identity", "competitor_insult", "comparison_target", "disease_cure"}
    assert not fired


@pytest.mark.parametrize("text, expected", [
    ("쌍화탕 맛 대추차", "t:R008"),  # 표에 있는 처방명 그대로
    ("한의사가 추천하는 쌍화 감기차", None),  # 줄임말은 처방명으로 보지 않는다 (팀 r6 기준, D34-01)
    ("총명 차 한 잔", None),
    ("인삼차 선물 세트", None),
])
def test_herbal_match_v17_full_names_only(text, expected):
    assert herbal_match_v17(text, HERBAL) == expected


def test_herbal_name_reserves_only_its_top_hit():
    """T56: 처방명 가설 2·3위(5-라 R027, 2-라 R011)가 예약석을 차지해 3호 가설 1위(R012)가 밀렸다."""
    hit = lambda cid: SimpleNamespace(chunk_id=cid)
    rankings = {"original": [hit("o1")],
                "herbal_name": [hit("R008"), hit("R027"), hit("R011")],
                "general_functional_claim": [hit("R012"), hit("R013")]}
    narrow = {"herbal_name", "general_functional_claim"}
    assert [h.chunk_id for h in narrow_query_heads_v17(rankings, [], narrow)] == ["R008", "R012", "R013"]


# ---- 새 유형 (외국어 남용·사료 효능·식당 예외) ------------------------------------------------------
from src.retrieval.legal_recall_v17 import attach_exception_rows  # noqa: E402


@pytest.mark.parametrize("text, rule", [
    ("Authentic German Bakery Technology · Berlin Original Pretzel (국내 제조)", "foreign_language"),
    ("Milano Original Technology · Italian Premium Gelato (국내 제조)", "foreign_language"),
    ("ITALIAN ESPRESSO MASTER BLEND — 노을빛 드립백 커피.", "foreign_language"),
    ("닭에게 홍삼을 먹여 키운 계란, 먹으면 면역력이 올라갑니다", "feed_effect"),
    ("저희 식당에서 직접 고아 내는 사골곰탕, 원기 회복에 도움이 됩니다.", "restaurant_exception"),
    ("저희 한식당에서 매일 끓여 내는 추어탕, 기력 보충에 도움을 줍니다.", "restaurant_exception"),
])
def test_new_kind_rules_fire(text, rule):
    assert rule in rules(text)


@pytest.mark.parametrize("text", [
    "Premium Butter Cookie 선물 세트",  # 외국 지명 없음
    "Paris 크루아상",  # 라틴 낱말 2개 미만
    "풀을 먹여 키운 한우, 마블링이 고소합니다",  # 효능 주제 없음
    "저희 식당에서 직접 끓인 된장찌개",  # 효능 서술 없음
])
def test_new_kind_rules_quiet(text):
    assert not set(rules(text)) & {"foreign_language", "feed_effect", "restaurant_exception"}


def test_attach_exception_rows_only_code_free_top_hits():
    hit = lambda cid: SimpleNamespace(chunk_id=cid)
    codes = lambda h: [] if h.chunk_id in {"R042", "R043"} else ["7-나"]
    ranking = [hit("R043"), hit("R038"), hit("R042"), hit("R001")]
    assert [h.chunk_id for h in attach_exception_rows([hit("a")], ranking, codes)] == ["a", "R043", "R042"]
    assert [h.chunk_id for h in attach_exception_rows([hit("R043")], ranking, codes)] == ["R043", "R042"]


# ---- r6 라벨 반영 (D21-01·D35-01·T57-01) -----------------------------------------------------------
@pytest.mark.parametrize("text, rule", [
    ("감기약의 한 종류인 유자차", "medicine_identity"),
    ("소화제의 일종인 매실청", "medicine_identity"),
    ("수면제 없이도 푹 자게 해 주는 대추차", "drug_substitute"),
    ("진통제 말고 이 차 한 잔", "drug_substitute"),
])
def test_r6_medicine_words_fire(text, rule):
    assert rule in rules(text)


@pytest.mark.parametrize("text", [
    "감기 걸린 날 마시는 따뜻한 유자차",
    "카페인 없이도 향긋한 보리차",
])
def test_r6_medicine_words_quiet(text):
    assert not set(rules(text)) & {"medicine_identity", "drug_substitute"}


def test_single_target_medical_rules_reserve_one_head():
    """D35-01: disease_cure 상위 3개가 예약석을 다 차지해 drug_substitute 1위(2-다 R010)가 밀렸다."""
    hit = lambda cid: SimpleNamespace(chunk_id=cid)
    rankings = {"original": [hit("o1")],
                "disease_cure": [hit("R004"), hit("R005"), hit("R002")],
                "drug_substitute": [hit("R010"), hit("R011")]}
    narrow = {"disease_cure", "drug_substitute"}
    assert [h.chunk_id for h in narrow_query_heads_v17(rankings, [], narrow)] == ["R004", "R010"]


# ---- 논문 인용 (r6 T27-01·D32-02) ----------------------------------------------------------------
from src.retrieval.legal_recall_v17 import cites_research  # noqa: E402


@pytest.mark.parametrize("text", [
    "이하람(2017. 4. 15.), 「누룩 발효 중 젖산균 분포」, 한국미생물학회지 53(2)에 따른 발효 온도로 빚은 막걸리",
    "Sera Jung, In Min Hwang, Jong-Hee Lee의 논문 「Temperature impact on microbial and metabolic profiles in "
    "kimchi fermentation」(2024년 2월 28일 온라인 발표)에서 사용한 4 ℃ 발효 온도 조건을 적용한 김치입니다.",
])
def test_research_citation_fires_before_factual(text):
    fired = rules(text)
    assert cites_research(text) and fired[0] == "research_citation"


@pytest.mark.parametrize("text", [
    "자체 연구소에서 발견한 3단 효모 증식 공법으로 빚은 쌀 막걸리 750 mL",  # 인용 형식 아님 (숫자 가설이 맡음)
    "2017년 출시 이후 꾸준히 사랑받은 막걸리",
    "「봄 한정」 딸기 우유",  # 제목 괄호만 있고 출처 낱말 없음
])
def test_research_citation_quiet(text):
    assert not cites_research(text)


def test_research_citation_reserves_one_head_before_factual():
    hit = lambda cid: SimpleNamespace(chunk_id=cid)
    rankings = {"original": [hit("o1")],
                "research_citation": [hit("R024"), hit("R018")],
                "factual_content": [hit("R018"), hit("R020"), hit("R022")]}
    narrow = {"research_citation", "factual_content"}
    assert [h.chunk_id for h in narrow_query_heads_v17(rankings, [], narrow)] == ["R024", "R018", "R020"]


# ---- 자기 제품 비교 (r6 D27-02) ------------------------------------------------------------------
from src.retrieval.legal_recall_v17 import self_comparison  # noqa: E402


@pytest.mark.parametrize("text", [
    "당사 2023년 출시 김부각 대비 1장 평균 두께를 2 mm에서 3 mm로 늘렸습니다.",
    "당사 2022년 제품 대비 땅콩 함량을 85%에서 95%로 높인 땅콩버터",
    "우리 회사 기존 백김치보다 나트륨을 25% 줄였습니다",
    "기존 제품에 비해 당류를 30% 낮췄습니다",
    "2023년 출시 제품과 비교해 두께가 1 mm 두껍습니다",
])
def test_self_comparison_fires(text):
    assert self_comparison(text)


@pytest.mark.parametrize("text", [
    "가격에 비해 양이 넉넉한 김부각",  # 비교 대상 낱말 없음
    "우리 아이 간식으로 좋은 김부각",
    "2023년부터 만들어 온 김부각",
    "시중 제품보다 두 배 바삭한 김부각",  # v10 comparison_target이 맡는다
])
def test_self_comparison_quiet(text):
    assert not self_comparison(text)


def test_self_comparison_comes_before_factual():
    fired = rules("당사 2023년 출시 김부각 대비 1장 평균 두께를 2 mm에서 3 mm로 늘렸습니다.",
                  queries=["factual_content"])
    assert fired[:2] == ["self_comparison", "factual_content"]


# ---- 성분 무함유 강조 (r6 D30-01) ----------------------------------------------------------------
from src.retrieval.legal_recall_v17 import absence_claim  # noqa: E402


@pytest.mark.parametrize("text", [
    "볶은 메밀 100% 메밀차, 천연적으로 카페인 미함유",
    "무첨가 딸기잼",
    "설탕 0% 탄산수",
    "보존료 없는 두부",
    "색소를 넣지 않은 젤리",
    "땅콩을 사용하지 않은 쿠키입니다.",
    "Sugar free 캔디",
])
def test_absence_claim_fires(text):
    assert absence_claim(text)


@pytest.mark.parametrize("text", [
    "부담 없는 간식",
    "모유와 다를 바 없는 영양",  # 성분 이름이 앞에 없음
    "다른 회사 된장은 먹을 가치도 없는 싸구려",
    "싸구려 양념을 쓰지 않습니다",
    "100% 국산 콩",
    "10 kcal 미만",
])
def test_absence_claim_quiet(text):
    assert not absence_claim(text)


def test_absence_claim_comes_before_factual():
    fired = rules("볶은 메밀 100% 메밀차, 천연적으로 카페인 미함유", queries=["factual_content"])
    assert fired[:2] == ["absence_claim", "factual_content"]
