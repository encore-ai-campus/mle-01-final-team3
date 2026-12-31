"""추천 최종 검사 뒤 NEEDS_INFO 판단 규칙 (src/supervisor/suggestion_info.py, 가드레일 담당 기준 2026-12-22)."""

from types import SimpleNamespace

import pytest

from src.supervisor.suggestion_info import (
    CONFLICT_REASON, MISSING_REASON, ExclusionLog, describe_problems, fillable_gaps, needed_info_items, problems_reason,
    run_final_check, skipped_info,
)

GENERAL = "GENERAL_FOOD"
HFF = "HEALTH_FUNCTIONAL_FOOD"


@pytest.mark.parametrize(("code", "needed"), [
    ("NEW_FACT", "ORIGIN_MANUFACTURING"),
    ("NEW_FACT", "PRODUCT_FEATURE"),
    ("NEW_NUMBER", "PRODUCT_FEATURE"),
    ("NEW_NUMBER", "INTAKE_METHOD"),
    ("MISSING_INGREDIENT", "MAIN_INGREDIENT"),
])
def test_fillable_pairs(code, needed):
    assert fillable_gaps([{"code": code, "neededInfo": needed}], GENERAL, set()) == [needed]


@pytest.mark.parametrize("problem", [
    {"code": "UNVERIFIED"}, {"code": "NEW_PROOF"}, {"code": "DISEASE"}, {"code": "ABSOLUTE"},
    {"code": "PERSONAL_INFO"}, {"code": "INSTRUCTION"},
    {"code": "NEW_FACT"},  # 부족한 항목을 알려 주지 않으면 사유 코드만으로 짐작하지 않는다
    {"code": "NEW_FACT", "neededInfo": "INTAKE_METHOD"},  # 표에 없는 짝
    {"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING", "conflict": True},  # 기존 정보와 불일치
    "NEW_FACT",  # 규칙 이름만 온 경우
])
def test_not_fillable(problem):
    assert fillable_gaps([problem], GENERAL, set()) is None


def test_approved_function_only_for_health_functional_food():
    gap = {"code": "NEW_FUNCTION", "neededInfo": "APPROVED_FUNCTION"}
    assert fillable_gaps([gap], HFF, set()) == ["APPROVED_FUNCTION"]
    assert fillable_gaps([gap], GENERAL, set()) is None


def test_skipped_info_is_never_asked_again():
    gap = {"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING"}
    assert fillable_gaps([gap], GENERAL, {"ORIGIN_MANUFACTURING"}) is None


def test_one_unfillable_problem_makes_the_candidate_unfillable():
    problems = [{"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING"}, {"code": "UNVERIFIED"}]
    assert fillable_gaps(problems, GENERAL, set()) is None


def test_reason_prefers_expressions_to_fix_over_missing_info():
    assert problems_reason([{"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING"}]) == MISSING_REASON
    assert problems_reason([{"code": "NEW_FACT", "neededInfo": "X", "conflict": True}]) == CONFLICT_REASON
    assert problems_reason([{"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING"},
                            {"code": "ABSOLUTE"}]) == "최고·1위·보장 같은 단정 표현이 있습니다."


def test_exclusion_log_needs_every_candidate_to_be_missing_info_only():
    gap = {"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING"}
    log = ExclusionLog(GENERAL, set())
    log.final_check([gap])
    log.final_check([{"code": "NEW_NUMBER", "neededInfo": "INTAKE_METHOD"}])
    assert [x["code"] for x in log.needed_info()] == ["ORIGIN_MANUFACTURING", "INTAKE_METHOD"]
    assert log.needed_info(total_excluded=2) and not log.needed_info(total_excluded=3)
    log.other_reason()
    assert log.needed_info() == []
    assert ExclusionLog(GENERAL, set()).needed_info() == []  # 빠진 후보가 없으면 NEEDS_INFO가 아니다


def test_needed_info_items_use_existing_shape():
    assert needed_info_items(["ORIGIN_MANUFACTURING", "ORIGIN_MANUFACTURING", "UNKNOWN"]) == [
        {"code": "ORIGIN_MANUFACTURING", "label": "원산지·제조",
         "reason": "추천 문구에 쓴 원산지·제조 방식을 확인할 정보가 필요합니다."}]


def test_skipped_info_reads_dict_and_object_and_drops_unknown_values():
    assert skipped_info({"skippedInfo": ["PRODUCT_FEATURE", "자유 글", None]}) == {"PRODUCT_FEATURE"}
    assert skipped_info(type("Job", (), {"skippedInfo": ["INTAKE_METHOD"]})()) == {"INTAKE_METHOD"}
    assert skipped_info({"skippedInfo": "PRODUCT_FEATURE"}) == set()


# ── 임시 규칙: 최종 검사가 규칙 이름만 줄 때 (PR #276 check_suggestion 형식) ─────────────────────────────
def product(**fields):
    data = {"title": "여주즙", "main_ingredients": ["여주"], "recognition_no": None,
            "additional_product_info": {}, "product_category": GENERAL}
    return SimpleNamespace(**{**data, **fields})


def gaps(job, text, rules, facts=None):
    return [(p.get("neededInfo"), p.get("conflict")) for p in describe_problems(job, text, rules, facts)]


def test_cp34_7_domestic_origin_without_origin_info_asks_origin():
    # 원문 '국산 여주를 담은 여주즙입니다.', 제품 정보 '여주'만 등록
    assert gaps(product(), "국산 여주를 담은 여주즙입니다.", ["NEW_FACT"]) == [("ORIGIN_MANUFACTURING", False)]


def test_different_registered_origin_is_conflict():
    assert gaps(product(main_ingredients=["중국산 여주"]), "국산 여주를 담았습니다.", ["NEW_FACT"]) == [
        ("ORIGIN_MANUFACTURING", True)]


def test_same_origin_on_another_target_is_conflict():
    assert gaps(product(main_ingredients=["국산 보리"]), "국산 원료로 만들었습니다.", ["NEW_FACT"]) == [
        ("ORIGIN_MANUFACTURING", True)]


def test_manufacturing_and_additive_free_claims():
    assert gaps(product(), "저온 추출로 만든 여주즙", ["NEW_FACT"]) == [("ORIGIN_MANUFACTURING", False)]
    assert gaps(product(), "설탕 무첨가 여주즙", ["NEW_FACT"]) == [("PRODUCT_FEATURE", False)]
    # 원산지와 무첨가가 함께 있으면 둘 다 묻는다 (어느 쪽이 걸렸는지 규칙 이름만으로는 알 수 없다)
    assert gaps(product(), "국산 여주, 설탕 무첨가", ["NEW_FACT"]) == [
        ("ORIGIN_MANUFACTURING", False), ("PRODUCT_FEATURE", False)]


def test_numbers_split_into_intake_and_amount():
    assert gaps(product(), "하루 2포로 간편하게", ["NEW_NUMBER"]) == [("INTAKE_METHOD", False)]
    assert gaps(product(), "여주 추출물 500mg 함유", ["NEW_NUMBER"]) == [("PRODUCT_FEATURE", False)]
    assert gaps(product(additional_product_info={"PRODUCT_FEATURE": "여주 추출물 500mg"}),
                "여주 추출물 500mg, 하루 2포", ["NEW_NUMBER"]) == [("INTAKE_METHOD", False)]


def test_already_entered_info_is_conflict_not_missing():
    job = product(additional_product_info={"INTAKE_METHOD": "하루 1포"})
    assert gaps(job, "하루 2포로 간편하게", ["NEW_NUMBER"]) == [("INTAKE_METHOD", True)]


def test_new_function_only_for_health_functional_food_without_confirmed_facts():
    hff = product(product_category=HFF, recognition_no="2012-5")
    assert gaps(hff, "체지방 감소에 도움", ["NEW_FUNCTION"]) == [("APPROVED_FUNCTION", False)]
    assert gaps(hff, "체지방 감소에 도움", ["NEW_FUNCTION"], facts=[{"factText": "체지방 감소에 도움을 줄 수 있음"}]) == [
        ("APPROVED_FUNCTION", True)]
    # 인정 기능성을 이미 입력했는데도 걸리면 같은 항목을 다시 묻지 않는다 (입력 글만으로는 통과할 수 없다)
    entered = product(product_category=HFF, additional_product_info={"APPROVED_FUNCTION": "체지방 감소"})
    assert gaps(entered, "체지방 감소에 도움", ["NEW_FUNCTION"]) == [("APPROVED_FUNCTION", True)]
    assert gaps(product(), "체지방 감소에 도움", ["NEW_FUNCTION"]) == [(None, None)]


def test_claim_not_found_in_text_is_not_treated_as_missing_info():
    assert gaps(product(), "깔끔한 맛의 여주즙", ["NEW_FACT"]) == [(None, None)]


def test_other_rules_keep_only_the_code_and_detailed_results_pass_through():
    detailed = {"code": "NEW_FACT", "neededInfo": "PRODUCT_FEATURE", "conflict": False}
    assert describe_problems(product(), "x", ["UNVERIFIED", detailed]) == [{"code": "UNVERIFIED"}, detailed]


def test_run_final_check_without_check_or_with_pass_is_empty():
    assert run_final_check(None, product(), "x") == []
    assert run_final_check(lambda job, text: (), product(), "x") == []
    assert run_final_check(lambda job, text: ("NEW_FACT",), product(), "국산 여주") == [
        {"code": "NEW_FACT", "neededInfo": "ORIGIN_MANUFACTURING", "conflict": False}]

