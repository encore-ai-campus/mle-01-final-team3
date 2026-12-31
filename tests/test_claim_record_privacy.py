"""완료 통지의 확인 기록(claimRecords)에 하는 개인정보 검사."""
import pytest

from src.supervisor.review_worker import _check_completion_privacy
from src.supervisor.suggestion import text_hash


def completion(digest, **claim):
    return {"schemaVersion": "1.0", "reviewId": "r", "runStatus": "SUCCEEDED", "report": {"summary": "이상 없음"},
            "claimRecords": [{"textHash": digest, "claims": [{"text": "부드러운 배즙", "evidence": [], **claim}]}]}


@pytest.mark.parametrize("digest", ["a" * 20 + "0212345678" + "b" * 34, "a" * 20 + "01012345678" + "b" * 33])
def test_digits_inside_a_text_hash_are_not_a_phone_number(digest):
    sent = completion(digest)
    assert _check_completion_privacy(sent) is sent


def test_text_that_once_failed_by_its_hash_is_sent():
    sent = completion(text_hash("따끈하게 데워 드세요"))
    assert _check_completion_privacy(sent) is sent


@pytest.mark.parametrize("changed", [
    completion("a" * 64, text="문의 010-1234-5678"),
    completion("a" * 64, value="02-1234-5678"),
    completion("010-1234-5678"),
])
def test_personal_data_in_a_record_is_still_refused(changed):
    assert _check_completion_privacy(changed)["runStatus"] == "FAILED"
