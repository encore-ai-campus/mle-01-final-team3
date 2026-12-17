"""Agent 실패 통지의 화면 문구·retryable이 연동 문서(설계서 7장) 실패 코드 표와 같은지, 자세한 원인은 로그에만 남는지 확인한다."""

import logging
import re
from pathlib import Path

import pytest

from src.supervisor.fixed_review import FAILURES, evaluate
from src.supervisor.review_jobs import ReviewJob


DOC = Path(__file__).resolve().parents[1] / "docs" / "백엔드" / "백엔드_검토흐름_Agent연동.md"
ROW = re.compile(r"^\| `([A-Z_]+)` \| Agent \| [^|]+ \| ([^|]+) \| `(true|false)`", re.M)


def doc_failures() -> dict[str, tuple[str, bool]]:
    """연동 문서 '실패 코드' 표에서 Agent가 보내는 코드의 (message, retryable)을 읽는다."""
    rows = {code: (message.strip(), retryable == "true") for code, message, retryable in ROW.findall(DOC.read_text(encoding="utf-8"))}
    assert len(rows) == 7, f"연동 문서의 Agent 실패 코드는 7개여야 합니다: {sorted(rows)}"
    return rows


def test_supervisor_failure_messages_match_the_contract_table():
    table = doc_failures()
    for code, expected in FAILURES.items():
        assert code in table, f"{code}가 연동 문서 실패 코드 표에 없습니다"
        assert expected == table[code], f"{code}의 문구·retryable이 연동 문서와 다릅니다"


def make_job(**overrides) -> ReviewJob:
    data = {
        "schemaVersion": "1.0", "runId": "run_log_001", "reviewId": "revw_001", "stage": "AI_SCREENING",
        "title": "일반식품 광고", "productCategory": "GENERAL_FOOD", "channel": "DETAIL_PAGE",
        "mainIngredients": [], "text": "첫 문장입니다.", "attachments": [],
    }
    return ReviewJob.model_validate({**data, **overrides})


def unused_judge(job, search):
    pytest.fail("판정 모델까지 가면 안 됩니다.")


@pytest.mark.parametrize(("overrides", "code", "cause"), [
    ({"attachments": [{"attachmentId": "att_001", "filename": "a.pdf", "url": "https://backend.example.invalid/f"}]},
     "INVALID_INPUT", "첨부 1개"),
    ({}, "SEARCH_FAILED", "missing.json"),
])
def test_failure_cause_goes_to_log_not_to_screen_message(tmp_path, caplog, overrides, code, cause):
    with caplog.at_level(logging.WARNING, logger="src.supervisor.fixed_review"):
        result = evaluate(make_job(**overrides), tmp_path / "missing.json", unused_judge)

    assert result["runStatus"] == "FAILED"
    assert (result["error"]["code"], result["error"]["message"], result["error"]["retryable"]) == (code, *FAILURES[code])
    assert cause not in result["error"]["message"]
    log = caplog.text
    assert "runId=run_log_001" in log and f"code={code}" in log and cause in log
    assert "backend.example.invalid" not in log  # 첨부 URL은 로그에 남기지 않는다
