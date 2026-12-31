"""문구를 접수자가 등록한 정보와 견준다: 일치(미검증), 미등록, 불일치를 구분하고 모르는 말은 일치로 보지 않는다."""
from pathlib import Path

import httpx
import pytest

from src.guardrail import registered as r
from src.supervisor import fixed_review

ROOT = Path(__file__).resolve().parents[1]
JUICE = r.product_of("여주즙", ["여주"], {"PRODUCT_FEATURE": "1포 80ml, 30포 구성"})
SYRUP = r.product_of("도라지청", ["도라지"], {"PRODUCT_FEATURE": "국산 도라지를 8시간 달였습니다", "INTAKE_METHOD": "한 스푼을 따뜻한 물에 타서 드세요"})
MIXED = r.product_of("보리콩차", ["보리", "콩"], {"ORIGIN_MANUFACTURING": "국산 보리를 볶았습니다. 수입산 콩을 삶았습니다"})
PILL = r.product_of("푸른솔정", ["은행잎추출물"], {"INTAKE_METHOD": "1일 1회, 1회 1캡슐"}, category="HEALTH_FUNCTIONAL_FOOD")


def test_backend_and_agent_read_the_same_way():
    one, two = (ROOT / p for p in ("src/guardrail/registered.py", "src/backend/app/reviews/registered.py"))
    assert one.read_text(encoding="utf-8") == two.read_text(encoding="utf-8")


@pytest.mark.parametrize("product, text", [
    (JUICE, "여주를 담은 80ml 여주즙, 총 30포로 만나보세요."), (JUICE, "매일 간편하게 챙기는 여주즙, 80ml 30포 구성"), (JUICE, "여주즙 0.08L 30포"), (JUICE, "여주즙 총 2400ml"),
    (SYRUP, "국산 도라지를 8시간 정성껏 달인 도라지청"), (SYRUP, "한 스푼씩 따뜻한 물에 타서 즐기는 국산 도라지청"),
    (MIXED, "국산 보리를 볶은 보리콩차"), (SYRUP, "오늘 하루를 담은 8시간 달인 도라지청"), (PILL, "1일 1회 1캡슐, 푸른솔정")])
def test_what_is_registered_matches(product, text):
    assert r.read(text, product).clean and r.read(text, product).statements


@pytest.mark.parametrize("product, text, needed, conflict", [
    (JUICE, "여주즙 1봉 999g", "PRODUCT_FEATURE", False), (JUICE, "여주즙 90ml", "PRODUCT_FEATURE", True), (JUICE, "여주즙 31포", "PRODUCT_FEATURE", True),
    (JUICE, "여주즙 80ml, 하루 한 포", "INTAKE_METHOD", False), (JUICE, "수제 여주즙", "ORIGIN_MANUFACTURING", False), (JUICE, "국산 여주즙", "ORIGIN_MANUFACTURING", False),
    (SYRUP, "중국산 도라지청", "ORIGIN_MANUFACTURING", True), (SYRUP, "9시간 달인 도라지청", "PRODUCT_FEATURE", True), (PILL, "1일 2캡슐 푸른솔정", "INTAKE_METHOD", True)])
def test_missing_and_conflicting_are_told_apart(product, text, needed, conflict):
    found = r.problems(r.read(text, product))
    assert {"neededInfo": needed, "conflict": conflict}.items() <= next(p for p in found if p["neededInfo"] == needed).items()


@pytest.mark.parametrize("product, text", [
    (JUICE, "여주 80ml를 담은 여주즙"), (JUICE, "80ml의 여주를 담은 여주즙"), (JUICE, "30포에 80ml 여주즙"), (JUICE, "여주즙 80ml 이상"), (JUICE, "여주즙 1포에 비타민 80ml"),
    (JUICE, "혈당을 낮추는 여주즙 80ml"), (JUICE, "안전한 여주즙 80ml"), (JUICE, "가마솥에 고은 여주즙 80ml"), (JUICE, "여주즙 삼십포"), (JUICE, "여주즙 80ml, 30포 드세요"), (JUICE, "여주 1포 80ml"), (JUICE, "한 포씩 챙기는 여주즙 30포를 매일"),
    (SYRUP, "8시간 든든한 도라지청"), (SYRUP, "오늘 아침에 달인 도라지청"), (JUICE, "매일 새벽에 만든 여주즙 80ml"), (MIXED, "국산 콩을 담은 보리콩차"), (MIXED, "삶은 보리를 담은 보리콩차")])
def test_a_registered_word_does_not_carry_another_claim(product, text):
    assert not r.read(text, product).clean


@pytest.mark.parametrize("text", ["여주즙 한 숟갈, 웃음 한 번", "달콤한 한 봉지", "정성을 담은 한 병"])
def test_one_of_something_is_not_an_amount(text):
    assert not r.read(text, JUICE).statements


def test_registration_never_supports_an_effect_and_a_denial_registers_nothing():
    claimed = r.product_of("여주즙", ["여주"], {"PRODUCT_FEATURE": "혈당을 낮춰 줍니다. HACCP 인증. 국산이 아닙니다"})
    for text in ("혈당을 낮춰 주는 여주즙", "HACCP 인증 여주즙", "국산 여주즙"):
        assert not r.read(text, claimed).clean


def test_excluded_information_is_not_used():
    product = r.product_of("여주즙", ["여주"], {"PRODUCT_FEATURE": "1포 80ml"}, skipped=["PRODUCT_FEATURE"])
    assert not r.read("여주즙 80ml", product).clean


class Client:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def post(self, url, **_):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, request=httpx.Request("POST", url))


@pytest.mark.parametrize("answers, status, calls", [
    ([httpx.ConnectError("x"), 200], 200, 2), ([503, httpx.RemoteProtocolError("x"), 200], 200, 3), ([503, 503, 503], 503, 3), ([500], 500, 1), ([200], 200, 1)])
def test_a_dropped_judge_call_is_tried_again_a_few_times(monkeypatch, answers, status, calls):
    monkeypatch.setattr(fixed_review.time, "sleep", lambda _: None)
    client = Client(*answers)
    assert fixed_review._post_judge(client, "http://127.0.0.1:1/v1").status_code == status and client.calls == calls


@pytest.mark.parametrize("url, error, calls", [
    ("http://127.0.0.1:1/v1", httpx.ConnectError("x"), 3), ("http://127.0.0.1:1/v1", httpx.ReadTimeout("x"), 1), ("https://api.openai.com/v1", httpx.ConnectError("x"), 1)])
def test_retries_stop(monkeypatch, url, error, calls):
    """횟수를 넘기거나, 서버가 아직 만들고 있을 수 있거나, 유료 API면 다시 부르지 않는다."""
    monkeypatch.setattr(fixed_review.time, "sleep", lambda _: None)
    client = Client(*[error] * 5)
    with pytest.raises(type(error)):
        fixed_review._post_judge(client, url)
    assert client.calls == calls
