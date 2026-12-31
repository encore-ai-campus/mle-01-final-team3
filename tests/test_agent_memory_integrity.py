"""메모리(체크포인터)의 문맥 분리와 저장·복구 무결성 (PostgreSQL 필요, GraphRAG 추론 엔진 산출물 2.3 검증).

- 문맥 분리: 서로 다른 검토 건의 심의를 동시에 돌려도 각 실행의 저장 상태에는 자기 광고 문구·검색 결과·진행 기록만 있다.
- 무결성: 재시도가 이어 쓴 검색 결과와 진행 기록이 원본과 같고(누락 없음), 재시도를 거듭해도 늘어나지 않으며(중복 없음),
  재시도가 원래 실행의 저장 상태를 바꾸지 않는다(오염 없음).
"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from src.retrieval.evidence_contract import SearchResult
from src.retrieval.progress import make_event
from src.supervisor.checkpoints import open_checkpointer
from src.supervisor.review_graph import evaluate_with_graph, thread_config
from test_agent_checkpoints import agent_db  # noqa: F401 - pytest 픽스처
from test_agent_retrieval_evidence import LAW_CHUNK, law_judge, make_job, response, result
from test_agent_review_jobs import agent_test_url  # noqa: F401 - pytest 픽스처

AS_OF = date(2026, 12, 1)
INDEX = response([])["indexVersion"]  # 검색기 대역 응답의 색인 버전 = 워커가 넘기는 활성 색인
REVIEWS = {  # 검토 건마다 다른 광고 문구
    "run_ctx_a": ("revw_ctx_a", "면역력 강화, 피로회복"),
    "run_ctx_b": ("revw_ctx_b", "관절이 부드러워지는 하루 한 알"),
    "run_ctx_c": ("revw_ctx_c", "혈압약 대신 마시는 차"),
}


def job_for(run_id, **overrides):
    review_id, text = REVIEWS[run_id]
    return make_job(runId=run_id, reviewId=review_id, text=text, **overrides)


def search_echoing_claim(request, on_progress=None):
    """요청 번호를 검색 결과에, 광고 문구를 진행 기록에 그대로 남기는 검색기. 섞이면 바로 드러난다."""
    claim = request["claim"]["text"]
    if on_progress is not None:
        on_progress(make_event("QUERY_EXPANDED", data={"queries": [claim]}))
        on_progress(make_event("LEGAL_TRACE", kind="graph_path", data={"claim": claim}))
    payload = response([result(LAW_CHUNK)],
                       targets={"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "NO_MATCH"})
    return SearchResult.model_validate({**payload, "requestId": request["requestId"]})


class Sink:
    def __init__(self):
        self.events = []
        self.emit = lambda step, status="DONE", **kw: self.events.append(make_event(step, status, **kw))

    def __call__(self, event):
        self.events.append(event)


def saved(saver, job):
    return saver.get_tuple(thread_config(job)).checkpoint["channel_values"]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def stable(events):
    """시각·순번을 뺀 진행 기록 (재시도 때 다시 보낼 때 시각만 새로 붙는다)."""
    return [{k: v for k, v in e.items() if k not in ("occurredAt", "seq")} for e in events]


# ── 문맥 분리 ─────────────────────────────────────────────────────

def test_concurrent_reviews_keep_their_own_state(agent_db):  # noqa: F811
    def run(run_id):
        with open_checkpointer(agent_db) as saver:  # 운영처럼 표를 먼저 만들어 둔다 (처음 동시에 여는 경우는 test_agent_checkpoints.py에서 확인)
            return evaluate_with_graph(job_for(run_id), search_echoing_claim, law_judge, AS_OF,
                                       on_progress=Sink(), checkpointer=saver)

    with open_checkpointer(agent_db):  # 운영처럼 표를 먼저 만들어 둔다 (처음 만들 때 동시에 열면 교착이 난다: 2.3 참고)
        pass
    with ThreadPoolExecutor(max_workers=len(REVIEWS)) as pool:
        completions = dict(zip(REVIEWS, pool.map(run, REVIEWS)))

    with open_checkpointer(agent_db) as saver:
        for run_id, (review_id, text) in REVIEWS.items():
            state = saved(saver, job_for(run_id))
            others = [t for r, (_, t) in REVIEWS.items() if r != run_id]
            dumped = json.dumps(state, ensure_ascii=False)
            assert completions[run_id]["reviewId"] == review_id
            assert state["completion"]["reviewId"] == review_id
            assert state["request"]["claim"]["text"] == text
            assert state["request"]["requestId"] == f"{run_id}:s1"
            assert state["payload"]["requestId"] == f"{run_id}:s1"  # 검색 결과도 자기 요청의 것
            assert [e["data"].get("claim") or e["data"]["queries"][0] for e in state["search_events"]] == [text, text]
            assert not any(other in dumped for other in others)  # 다른 검토 건의 문구가 한 글자도 없다


def test_retry_reads_only_the_named_previous_run(agent_db):  # noqa: F811
    with open_checkpointer(agent_db) as saver:
        for run_id in ("run_ctx_a", "run_ctx_b"):
            evaluate_with_graph(job_for(run_id), search_echoing_claim, law_judge, AS_OF, checkpointer=saver)
        retry_b = make_job(runId="run_ctx_b2", reviewId="revw_ctx_b", text=REVIEWS["run_ctx_b"][1])
        evaluate_with_graph(retry_b, lambda request, on_progress=None: pytest.fail("검색하면 안 됩니다."), law_judge,
                            AS_OF, checkpointer=saver, previous_run_id="run_ctx_b",
                            active_index_version=INDEX)
        assert saved(saver, retry_b)["reused_from"] == "run_ctx_b"
        assert digest(saved(saver, retry_b)["payload"]) == digest(saved(saver, job_for("run_ctx_b"))["payload"])
        assert REVIEWS["run_ctx_a"][1] not in json.dumps(saved(saver, retry_b), ensure_ascii=False)


# ── 저장·복구 무결성 ────────────────────────────────────────────────

def test_reused_search_and_events_match_original_without_loss_or_duplication(agent_db):  # noqa: F811
    first = job_for("run_ctx_a")
    retries = [make_job(runId=f"run_ctx_a{n}", reviewId="revw_ctx_a", text=REVIEWS["run_ctx_a"][1]) for n in (2, 3)]
    with open_checkpointer(agent_db) as saver:
        first_sink = Sink()
        evaluate_with_graph(first, search_echoing_claim, law_judge, AS_OF, on_progress=first_sink, checkpointer=saver)
        original = saved(saver, first)
        before = digest(original)

    previous = first
    for retry in retries:  # 재시도의 재시도까지 (다른 연결 = 다른 워커)
        with open_checkpointer(agent_db) as saver:
            sink = Sink()
            completion = evaluate_with_graph(retry, lambda request, on_progress=None: pytest.fail("검색하면 안 됩니다."),
                                             law_judge, AS_OF, on_progress=sink, checkpointer=saver,
                                             previous_run_id=previous.run_id, active_index_version=INDEX)
            state = saved(saver, retry)
        assert completion["runStatus"] == "SUCCEEDED"
        assert state["reused_from"] == previous.run_id
        assert digest(state["payload"]) == digest(original["payload"])           # 검색 결과: 누락·변형 없음
        assert stable(state["search_events"]) == stable(original["search_events"])  # 진행 기록: 같은 2건
        assert len(state["search_events"]) == 2                                   # 재시도를 거듭해도 늘지 않는다
        replayed = [e for e in sink.events if e["step"] in ("QUERY_EXPANDED", "LEGAL_TRACE")]
        assert stable(replayed) == stable(original["search_events"])              # 화면에도 한 번씩만 다시 보낸다
        previous = retry

    with open_checkpointer(agent_db) as saver:
        assert digest(saved(saver, first)) == before                              # 원래 실행의 저장 상태는 그대로
