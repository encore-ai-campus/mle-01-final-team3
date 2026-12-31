"""심의 진행 기록 (실시간 경로 추적): Agent가 보내고 화면이 순번대로 받는다."""

from tests.helpers import API, INTERNAL, new_review

AT = "2026-12-11T10:00:03.812+09:00"


def ev(seq: int, step: str = "LEGAL_TRACE", kind: str | None = "DROPPED", status: str = "DONE", data=None) -> dict:
    event = {"seq": seq, "step": step, "status": status, "occurredAt": AT}
    if kind is not None:
        event["kind"] = kind
    if data is not None:
        event["data"] = data
    elif kind == "DROPPED":
        event["data"] = {"node": {"chunkId": "426e03491e10c123:B001:R017", "label": "별표 1 제4호", "title": "거짓·과장"},
                         "reason": "LOW_RELEVANCE", "detail": "‘과일 그대로’는 원재료 사실 표현"}
    return event


def post(agent_http, run_id: str, events: list[dict]):
    return agent_http.post(f"{INTERNAL}/review-runs/{run_id}/events", json={"events": events})


def test_agent_events_are_stored_and_read_in_seq_order(mkt, agent, agent_http):
    _, run_id = new_review(mkt)
    hop = {"from": {"chunkId": "law:8"}, "relation": "DEFINED_BY", "to": {"chunkId": "decree:3"}}
    r = post(agent_http, run_id, [
        ev(3, "EVIDENCE_SELECTED", None, data={"selected": []}),
        ev(1, "ACCEPTED", None),
        ev(2),
        ev(4, kind="HOP", data=hop),
    ])
    assert r.status_code == 200, r.text
    assert r.json() == {"stored": 4, "duplicates": 0, "rejected": []}

    body = mkt.get(f"{API}/review-runs/{run_id}/events").json()
    assert [i["seq"] for i in body["items"]] == [1, 2, 3, 4] and body["lastSeq"] == 4
    assert body["items"][0] == {"seq": 1, "step": "ACCEPTED", "status": "DONE", "occurredAt": "2026-12-11T10:00:03+09:00"}
    dropped = body["items"][1]
    assert dropped["kind"] == "DROPPED" and dropped["data"]["reason"] == "LOW_RELEVANCE"
    assert body["items"][3]["data"] == hop

    after = mkt.get(f"{API}/review-runs/{run_id}/events", params={"afterSeq": 2}).json()
    assert [i["seq"] for i in after["items"]] == [3, 4]
    empty = mkt.get(f"{API}/review-runs/{run_id}/events", params={"afterSeq": 4}).json()
    assert empty["items"] == [] and empty["lastSeq"] == 4


def test_resent_seq_keeps_the_first_event(mkt, agent, agent_http):
    _, run_id = new_review(mkt)
    assert post(agent_http, run_id, [ev(1, "ACCEPTED", None)]).json()["stored"] == 1
    again = post(agent_http, run_id, [ev(1, "JUDGING", None, "STARTED")]).json()
    assert again == {"stored": 0, "duplicates": 1, "rejected": []}
    items = mkt.get(f"{API}/review-runs/{run_id}/events").json()["items"]
    assert [i["step"] for i in items] == ["ACCEPTED"]


def test_invalid_events_are_skipped_one_by_one(mkt, agent, agent_http):
    _, run_id = new_review(mkt)
    bad = [
        ev(2, kind=None),                                       # LEGAL_TRACE인데 kind 없음
        ev(3, "ACCEPTED", "DROPPED"),                           # LEGAL_TRACE가 아닌데 kind 있음
        ev(4, data={"node": {"chunkId": "a"}, "reason": "WHATEVER"}),  # 사유 코드 목록 밖
        ev(5, data={"reason": "DUPLICATE"}),                   # node.chunkId 없음
        ev(6, kind="HOP", data={"from": {"chunkId": "a"}, "relation": "LIKES", "to": {"chunkId": "b"}}),
        ev(7, data={"node": {"chunkId": "a"}, "reason": "DUPLICATE", "detail": "가" * 101}),
        ev(301, "ACCEPTED", None),                              # 실행당 300건까지
        {**ev(8, "ACCEPTED", None), "occurredAt": "2026-12-11T10:00:03"},  # 시간대 없음
        ev(9, "ACCEPTED", None, data={"blob": "x" * (16 * 1024)}),       # 16KB 초과
        {**ev(10, "ACCEPTED", None), "runId": "run_x"},          # 계약에 없는 필드
    ]
    r = post(agent_http, run_id, [ev(1, "ACCEPTED", None), *bad])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stored"] == 1
    assert sorted(x["seq"] for x in body["rejected"]) == [2, 3, 4, 5, 6, 7, 8, 9, 10, 301]
    assert all(x["code"] == "INVALID" and x["fields"] for x in body["rejected"])


def test_unknown_run_and_auth(mkt, agent, agent_http, client):
    assert post(agent_http, "run_missing", [ev(1, "ACCEPTED", None)]).status_code == 404
    _, run_id = new_review(mkt)
    assert client.post(f"{INTERNAL}/review-runs/{run_id}/events", json={"events": [ev(1, "ACCEPTED", None)]}).status_code in (401, 403)
    assert client.get(f"{API}/review-runs/{run_id}/events").status_code == 401
    assert mkt.get(f"{API}/review-runs/run_missing/events").status_code == 404


def test_batch_shape_is_checked(mkt, agent, agent_http):
    _, run_id = new_review(mkt)
    assert post(agent_http, run_id, []).status_code == 422
    assert post(agent_http, run_id, [ev(i, "ACCEPTED", None) for i in range(1, 52)]).status_code == 422


def test_events_arriving_after_completion_are_kept(mkt, agent, agent_http):
    from tests.helpers import finish

    review_id, run_id = new_review(mkt)
    finish(agent_http, run_id, review_id)
    assert post(agent_http, run_id, [ev(1, "JUDGED", None, data={"decision": "UNSUITABLE",
                                                                 "violationCode": "3", "citedIds": []})]).json()["stored"] == 1
    body = mkt.get(f"{API}/review-runs/{run_id}/events").json()
    assert body["runStatus"] == "SUCCEEDED" and body["items"][0]["step"] == "JUDGED"


def test_stream_sends_events_then_end_for_a_finished_run(mkt, agent, agent_http):
    """SSE: 끝난 실행은 남은 기록을 id=seq로 보내고 end로 닫는다 (Last-Event-ID부터 이어 받기)."""
    from tests.helpers import finish

    review_id, run_id = new_review(mkt)
    post(agent_http, run_id, [ev(1, "ACCEPTED", None), ev(2, "JUDGING", None, status="STARTED")])
    finish(agent_http, run_id, review_id)
    r = mkt.get(f"{API}/review-runs/{run_id}/events/stream")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["x-accel-buffering"] == "no"
    assert "id: 1\nevent: progress\n" in r.text and "id: 2\nevent: progress\n" in r.text
    assert r.text.rstrip().endswith('event: end\ndata: {"runStatus": "SUCCEEDED", "lastSeq": 2}')

    resumed = mkt.get(f"{API}/review-runs/{run_id}/events/stream", headers={"Last-Event-ID": "1"})
    assert "id: 1\n" not in resumed.text and "id: 2\n" in resumed.text
    assert mkt.get(f"{API}/review-runs/run_none/events/stream").status_code == 404
