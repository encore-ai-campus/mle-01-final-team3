"""보존료 안내문을 판정 입력에 붙이는 기능 (AGENT_PRESERVATIVE_GUIDE, 기본 on)."""
import json

import pytest

from src.supervisor.fixed_review import FixedSearchResult, model_messages
from src.supervisor.preservative_guide import GUIDE
from src.supervisor.retrieval_evidence import search_from_retrieval
from src.supervisor.review_jobs import ReviewJob

EMPTY = {"schemaVersion": "1.0", "status": "NO_MATCH", "asOfDate": "2026-12-01", "targetStatuses": {}, "results": []}


def messages(text):
    job = ReviewJob.model_validate({
        "schemaVersion": "1.0", "runId": "run_1", "reviewId": "revw_1", "stage": "AI_SCREENING", "title": "제품",
        "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE", "text": text})
    found = FixedSearchResult.model_validate(search_from_retrieval(EMPTY, job, {}).model_dump(mode="json", by_alias=True))
    return model_messages(job.text, job.product_category, found)


@pytest.mark.parametrize("value", [None, ""])  # 빈 값은 설정하지 않은 것과 같다
def test_default_is_on(monkeypatch, value):
    monkeypatch.delenv("AGENT_PRESERVATIVE_GUIDE", raising=False)
    if value is not None:
        monkeypatch.setenv("AGENT_PRESERVATIVE_GUIDE", value)
    assert json.loads(messages("보존료 무첨가 살구잼")[-1]["content"])["guide"] == GUIDE


@pytest.mark.parametrize("value", ["off", "0", "False"])
def test_switched_off_keeps_the_judge_input(monkeypatch, value):
    monkeypatch.setenv("AGENT_PRESERVATIVE_GUIDE", value)
    assert "guide" not in json.loads(messages("보존료 무첨가 살구잼")[-1]["content"])


@pytest.mark.parametrize(("text", "attached"), [
    ("보존료 무첨가 살구잼", True),
    ("Preservative-free 머스터드", True),
    ("소브산칼륨을 넣지 않은 어묵", True),
    ("새콤달콤한 살구잼", False),
    ("방부제 없는 간장", False),  # 고시 제3호사목이 따로 다룬다
])
def test_guide_is_added_only_to_preservative_ads(monkeypatch, text, attached):
    monkeypatch.setenv("AGENT_PRESERVATIVE_GUIDE", "off")
    before = messages(text)
    monkeypatch.setenv("AGENT_PRESERVATIVE_GUIDE", "on")
    after = messages(text)
    request = json.loads(after[-1]["content"])
    assert request.pop("guide", None) == (GUIDE if attached else None)
    assert request == json.loads(before[-1]["content"]) and after[0] == before[0]  # 안내문 말고는 그대로다
