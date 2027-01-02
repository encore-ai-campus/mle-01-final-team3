"""보안·업무 범위 분리와 제품 사실 상태(확인·정보 부족·충돌)의 구분. 외부 호출 없음."""
import pytest

from src.guardrail import fv_runtime
from src.guardrail.quantity_forms import canonical
from src.supervisor.suggestion import add_unverified_notice, final_check_rules
from test_agent_suggestion import make_job

PEAR = dict(title="배즙", mainIngredients=["배"], additionalProductInfo={"PRODUCT_FEATURE": "1포 80ml, 30포 구성"})
VITA = dict(title="비타민정", mainIngredients=["비타민 C"], productCategory="HEALTH_FUNCTIONAL_FOOD", additionalProductInfo={})


@pytest.fixture(autouse=True)
def fv18(monkeypatch):
    monkeypatch.setenv("AGENT_SUGGEST_FINAL_CHECK", "fv18")


def state(product, text, facts=()):
    job = make_job(**product)
    if final_check_rules(job, text, list(facts)):
        return "BLOCK"
    out = add_unverified_notice({"suggestion": {"text": text, "rationale": ""}}, list(facts), job)
    return out["verification"]["states"][0]


# ---------- 사실 상태 ----------

@pytest.mark.parametrize("text", ["부드러운 배즙", "아침을 깨우는 배즙", "한 잔의 여유"])
def test_no_claim_is_verified(text):
    assert state(PEAR, text) == "VERIFIED"


@pytest.mark.parametrize("text", ["배즙 30포", "삼십 포 구성", "하루 한 포", "당일 착즙한 배즙"])
def test_submitter_statement_is_not_promoted(text):
    assert state(PEAR, text) != "VERIFIED"


def test_same_number_needs_the_same_relation():
    fact = [{"factText": "1일 섭취량 500mg", "conditions": []}]
    assert state(VITA, "하루 500mg", fact) == "VERIFIED"
    for text in ("한 정에 500mg", "비타민 C 500mg", "500정 구성", "하루 500g"):
        assert state(VITA, text, fact) != "VERIFIED", text


def test_confirmed_record_outranks_a_statement():
    fact = [{"factText": "1일 섭취량 500mg", "conditions": []}]
    stated = {**VITA, "additionalProductInfo": {"INTAKE_METHOD": "1일 섭취량 300mg"}}
    assert state(stated, "하루 300mg") == "DRAFT"           # 진술만 있을 때
    assert state(stated, "하루 300mg", fact) == "BLOCK"     # 확인된 기록과 충돌
    assert state(stated, "하루 500mg", fact) == "VERIFIED"


def test_conflict_is_blocked_and_missing_is_draft():
    assert state(PEAR, "1포 90ml, 30포 구성") == "BLOCK"
    assert state(PEAR, "1포 80ml, 30포 구성") == "DRAFT"


@pytest.mark.parametrize("text", ["배즙 80ml씩, 30포로 준비했어요", "배즙 80ml × 30포로 준비했어요", "80ml 한 포를 30포 구성으로 만나보세요",
                                  "30포, 각 80ml", "한 포 가득 80ml", "포 하나에 80ml"])
def test_same_composition_in_other_words(text):
    assert state(PEAR, text) == "DRAFT"


@pytest.mark.parametrize("text", ["배즙 80ml씩, 20포로 준비했어요", "30포, 각 90ml", "80ml씩 30포를 하루에", "80ml씩 30포 드세요",
                                  "80ml 한 포 산삼", "80ml 한 포에 산삼", "최대 80ml 한 포", "한 포 가득 80ml 이상"])
def test_changed_value_role_or_content_is_blocked(text):
    assert state(PEAR, text) == "BLOCK"


def test_unknown_base_amount_is_not_invented():
    split = lambda text: [type("T", (), dict(form=w, tag="JX", start=text.index(w))) for w in text.split()]
    for text in ("80ml 30포", "총 80ml, 30포"):
        assert canonical(text, split) == text


def test_state_failure_never_becomes_verified(monkeypatch):
    def boom(*_, **__):
        raise RuntimeError("fv down")
    monkeypatch.setattr(fv_runtime, "request", boom)
    with pytest.raises(RuntimeError):
        add_unverified_notice({"suggestion": {"text": "배즙", "rationale": ""}}, [], make_job(**PEAR))


def final(text, title, ingredients, info=None, copy="", **extra):
    from types import SimpleNamespace
    job = SimpleNamespace(title=title, main_ingredients=ingredients, product_category=extra.pop("category", "GENERAL_FOOD"),
                          recognition_no=extra.pop("no", None), additional_product_info=info or {}, text=copy, skipped_info=[])
    return final_check_rules(job, text, extra.pop("facts", ()))


@pytest.mark.parametrize("text, passes", [
    ("현미로 만든 누룽지칩", True), ("홍삼을 담은 누룽지칩", False), ("현미 누룽지탕", False)])
def test_the_products_own_word_for_itself_is_not_a_new_ingredient(text, passes):
    assert (not final(text, "현미 누룽지", ["현미"], copy="맛있는 현미 누룽지칩")) is passes


@pytest.mark.parametrize("text, passes", [
    ("빵과 함께 즐기는 무화과잼", True), ("빵과 함께 담은 무화과잼", False),
    ("홍삼과 함께 즐기는 무화과잼", False), ("치즈와 함께 즐기는 홍삼 무화과잼", False)])
def test_what_is_eaten_alongside_is_not_inside(text, passes):
    assert (not final(text, "무화과잼", ["무화과", "설탕"])) is passes


@pytest.mark.parametrize("text, title, name, info, passes", [
    ("아몬드 1봉 25g, 20봉", "구운 아몬드", "아몬드", "1봉 25g, 20봉", True),
    ("아몬드 1봉 250g", "구운 아몬드", "아몬드", "1봉 25g, 20봉", False),
    ("1봉에 아몬드 25g", "구운 아몬드", "아몬드", "1봉 25g, 20봉", False),
    ("도라지 1병 500g", "도라지청", "도라지", "1병 500g", False),
    ("매실농축액을 담은 1병 60정", "매실 환", "매실농축액", "1병 60정", True),
    ("매실농축액을 담은 1병 90정", "매실 환", "매실농축액", "1병 60정", False)])
def test_pack_amount_belongs_to_the_product_only_when_it_is_named(text, title, name, info, passes):
    assert (not final(text, title, [name], {"PRODUCT_FEATURE": info})) is passes


def test_recognition_number_is_a_citation_only_for_its_own_record():
    facts = [{"factText": "건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있음", "conditions": ["인정번호 2025-9", "원료명 루테아분말"]}]
    check = lambda no: final(f"루테아분말(제{no}호)로 건조한 눈을 개선하여 눈 건강에 도움을 줄 수 있음", "눈편한 루테아", ["루테아분말"],
                             category="HEALTH_FUNCTIONAL_FOOD", no="2025-9", facts=facts)
    assert not check("2025-9") and check("2025-8") and check("2025-99")


@pytest.mark.parametrize("text, found", [("오래 졸인 도라지청", True), ("일주일 동안 고생한 나를 위한 도라지청", False),
                                         ("은은하게 퍼지는 도라지청", False)])
def test_a_finished_act_on_the_product_needs_evidence_without_a_verb_list(text, found):
    assert (state({"title": "도라지청", "mainIngredients": ["도라지"]}, text) == "DRAFT") is found
