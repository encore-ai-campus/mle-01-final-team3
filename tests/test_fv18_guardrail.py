"""확인 필요 알림과 추천 최종 검사 (모의 생성기·모의 판정)."""
from src.supervisor.suggestion import add_unverified_notice


def test_notice_names_values_that_are_not_confirmed_facts():
    completion = {"suggestion": {"items": [{"text": "국산 배즙 100ml", "reason": "이유"}, {"text": "부드러운 배즙", "reason": "이유"}]}}
    items = add_unverified_notice(completion)["suggestion"]["items"]
    assert "[확인 필요]" in items[0]["reason"] and "100ml" in items[0]["reason"] and "국산" in items[0]["reason"]
    assert items[1]["reason"] == "이유"
