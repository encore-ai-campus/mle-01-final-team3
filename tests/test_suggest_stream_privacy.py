"""추천 생성 중의 실시간 기록(SSE)에는 검증을 통과한 문구만 나간다. 외부 호출 없음."""
import json

import pytest

from src.supervisor import review_worker as w
from src.supervisor.chatbot_agent import CHATBOT_SYSTEM_PROMPT, SKIPPED_INFO_PROMPT, Candidate, _draft_listener
from test_agent_suggestion import MemoryStore, make_job, passing_check


class Sink:
    def __init__(self):
        self.events = []

    def emit(self, step, status="DONE", *, kind=None, data=None):
        self.events.append((step, status, data))

    def close(self, timeout=5.0):
        pass


def run(candidates, check=passing_check, drafts=()):
    sink, sent = Sink(), []

    def generate(request, context, avoid):
        for draft in drafts:
            _draft_listener.get()(draft)
        return candidates

    job = make_job(title="여주즙", mainIngredients=["여주"], text="여주즙", baseReport=None, legalOpinion=None)
    w.run_one(MemoryStore(job), job.run_id, None, lambda *_: None, lambda _r, p: sent.append(p), chatbot_generator=generate,
              suggest_check=check, suggest_attempts=1, progress=lambda _run: sink)
    return sink.events, sent[-1]


def texts(events):
    return [d["text"] for _, _, d in events if d and "text" in d]


def test_drafts_leave_the_worker_as_a_count_only():
    events, _ = run([Candidate("여주로 만든 여주즙", "이유")], drafts=[["암이 낫"], ["암이 낫는 즙"], ["암이 낫는 즙", "둘째"]])
    assert [d for s, _, d in events if s == "SUGGEST_DRAFT"] == [{"count": 1}, {"count": 2}]
    assert "암이 낫" not in json.dumps(events, ensure_ascii=False) and texts(events) == ["여주로 만든 여주즙"]


def test_excluded_and_unchecked_candidates_are_never_sent():
    def check(job, text):
        ok = passing_check(job, text)
        return ok if "여주로" in text else {**ok, "report": {**ok["report"], "decision": "UNSUITABLE"}}
    events, done = run([Candidate("혈당 걱정 끝", "이유"), Candidate("여주로 만든 여주즙", "이유"), Candidate("문의 010-1234-5678", "이유")], check)
    assert texts(events) == ["여주로 만든 여주즙"] and done["runStatus"] == "SUCCEEDED"
    results = [(d["current"], d["result"]) for s, _, d in events if s == "SUGGEST_CHECKING" and "result" in d]
    assert results == [(1, "CHECKING"), (1, "EXCLUDED"), (2, "CHECKING"), (2, "PASSED"), (3, "EXCLUDED")]


@pytest.mark.parametrize("text", [CHATBOT_SYSTEM_PROMPT[:200], SKIPPED_INFO_PROMPT[:120], "여주즙 문의 hong@example.com"])
def test_a_judged_copy_with_internal_or_private_text_is_not_sent(text):
    """판정 모델이 적합이라 해도 지시문이나 개인정보가 든 문구는 완료 통지와 같은 검사로 막는다."""
    events, _ = run([Candidate(text, "이유")])
    assert texts(events) == [] and text[:30] not in json.dumps(events, ensure_ascii=False)
