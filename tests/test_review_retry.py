"""판정 전 재검색 루프(review_retry retry-v2): 회차별 방법 선택·상한·예산, 그래프 연동.

기본(루프 끔)은 기존 그래프와 같아야 한다. 켜면 안전장치(rescue) 대신, 찾은 법령 조항에서 3홉 인용 조항을
따라가고(새 조항이 다음 회차 출발점), 법령 근거가 0건이면 LLM 전략으로 다시 찾은 뒤 판정 모델을 1회만 부른다.
retry-v1은 운영 전략(guarded_v17_llm)에서 루프가 거의 돌지 않는 결함이 있었다. 그 상황을 실제 보강 함수로 시험한다.
"""
import json
from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from src.retrieval.evidence_contract import SearchResult
from src.supervisor.review_graph import build_review_graph, evaluate_with_graph, thread_config
from src.supervisor.review_plan import LLM_STRATEGY, RULE_STRATEGY, default_plan, plan_review
from src.supervisor.review_retry import (DEFAULT_RETRY_LIMIT, HOP_METHOD, RetryPolicy, evidence_gaps,
                                         hop_frontier, make_hop_augmenter, next_method, next_strategy,
                                         policy_from_env, retry_limit_from_env)
from test_agent_retrieval_evidence import LAW_CHUNK, law_judge, make_job, response, result, unused_judge

AS_OF = date(2026, 12, 1)


def recorded():
    from test_review_plan import recorded as _recorded
    return _recorded()


def no_law():
    """사례만 있고 법령 근거는 0건인 검색 응답."""
    return SearchResult.model_validate(response([result("e25157ee2a78cbf1:R005006", "REFERENCE_CASE")],
                                                targets={"LEGAL_PROVISION": "NO_MATCH", "REFERENCE_CASE": "FOUND"}))


def planner_picking(strategy):
    def rule(job, configured, supplement):
        return {**default_plan(configured, supplement), "strategy": strategy}
    return lambda job: plan_review(job, LLM_STRATEGY, True, planner=rule)


def raise_error(request):
    raise RuntimeError("색인 없음")


# ── 규칙 단위 테스트 ───────────────────────────────────────────────

def test_evidence_gaps_flags_too_few_legal_and_ignores_hard_failure():
    policy = RetryPolicy()
    empty = json.loads(no_law().model_dump_json(by_alias=True))
    full = json.loads(recorded().model_dump_json(by_alias=True))
    assert evidence_gaps(empty, policy)            # 법령 0건 → 부족
    assert not evidence_gaps(full, policy)         # 법령 있음 → 충분
    assert not evidence_gaps({**empty, "status": "FAILED"}, policy)  # 하드 실패는 다시 찾아 못 메움
    assert not evidence_gaps({}, policy)


def test_next_strategy_escalates_rule_to_llm_once_within_budget():
    rule_plan = {**default_plan(LLM_STRATEGY, True), "strategy": RULE_STRATEGY}
    assert next_strategy(rule_plan, [], openai_used=0) == LLM_STRATEGY
    assert next_strategy(rule_plan, [LLM_STRATEGY], 0) is None       # 이미 LLM을 썼다
    assert next_strategy(rule_plan, [], openai_used=1) is None       # 검색 OpenAI 상한을 이미 썼다
    assert next_strategy(default_plan(LLM_STRATEGY, True), [], 0) is None  # 처음부터 LLM 전략
    assert next_strategy(default_plan(RULE_STRATEGY, True), [], 0) is None  # 운영자가 OpenAI를 껐다
    assert next_strategy(None, [], 0) is None


def test_retry_limit_from_env_defaults_parses_and_floors_to_one():
    assert retry_limit_from_env({}) == DEFAULT_RETRY_LIMIT
    assert retry_limit_from_env({"AGENT_REVIEW_RETRY_LIMIT": "3"}) == 3
    assert retry_limit_from_env({"AGENT_REVIEW_RETRY_LIMIT": "0"}) == 1
    assert retry_limit_from_env({"AGENT_REVIEW_RETRY_LIMIT": "abc"}) == DEFAULT_RETRY_LIMIT
    assert policy_from_env({"AGENT_REVIEW_RETRY_LIMIT": "2"}).limit == 2


# ── 그래프 연동 테스트 ─────────────────────────────────────────────

def test_loop_off_by_default_keeps_old_graph_and_result():
    job = make_job()
    expected = evaluate_with_graph(make_job(), lambda request: recorded(), law_judge, AS_OF)
    actual = evaluate_with_graph(job, lambda request: recorded(), law_judge, AS_OF)
    assert actual == expected
    plain = build_review_graph(make_job(), raise_error, unused_judge).get_graph().nodes
    assert "retry" not in plain


def test_retry_node_present_and_supersedes_rescue_when_enabled():
    nodes = build_review_graph(make_job(), raise_error, unused_judge, planner=lambda job: {},
                               search_with=lambda s: raise_error, retry=RetryPolicy()).get_graph().nodes
    assert "retry" in nodes and "rescue" not in nodes  # 루프가 안전장치를 대신한다


def test_insufficient_evidence_researches_once_with_llm_then_judges():
    used = []

    def search_with(strategy):
        def search(request):
            used.append(strategy)
            return no_law() if strategy == RULE_STRATEGY else recorded()
        return search

    saver, job = InMemorySaver(), make_job()
    completion = evaluate_with_graph(job, lambda request: pytest.fail("search_with를 써야 합니다."), law_judge, AS_OF,
                                     planner=planner_picking(RULE_STRATEGY), search_with=search_with,
                                     retry=RetryPolicy(), checkpointer=saver)
    assert used == [RULE_STRATEGY, LLM_STRATEGY]        # 규칙 → LLM 한 번만 더 찾는다
    assert completion["runStatus"] == "SUCCEEDED"
    saved = saver.get_tuple(thread_config(job)).checkpoint["channel_values"]
    assert saved["retry_methods"] == [LLM_STRATEGY]      # 루프가 쓴 방법을 남긴다


def test_loop_stops_at_openai_budget_even_if_still_insufficient():
    used = []

    def search_with(strategy):
        def search(request):
            used.append(strategy)
            return no_law()                              # 두 전략 모두 법령 0건
        return search

    completion = evaluate_with_graph(make_job(), lambda request: pytest.fail("search_with를 써야 합니다."), law_judge,
                                     AS_OF, planner=planner_picking(RULE_STRATEGY), search_with=search_with,
                                     retry=RetryPolicy(limit=5))
    assert used == [RULE_STRATEGY, LLM_STRATEGY]          # 상한 5여도 예산이 없어 한 번에서 멈춘다
    assert completion is not None and "runStatus" in completion  # 지금까지 찾은 결과로 판정에 넘긴다


def test_no_retry_when_evidence_already_sufficient():
    used = []

    def search_with(strategy):
        def search(request):
            used.append(strategy)
            return recorded()
        return search

    evaluate_with_graph(make_job(), lambda request: recorded(), law_judge, AS_OF,
                        planner=planner_picking(RULE_STRATEGY), search_with=search_with, retry=RetryPolicy())
    assert used == [RULE_STRATEGY]                       # 첫 검색만, 충분하면 다시 찾지 않는다


# ── 3홉 확장 방법 ───────────────────────────────────────────────

REQUEST_ID = "run_ret_001:s1"   # retrieval_request가 make_job()으로 만드는 요청 번호 (보완 요청은 이 번호가 같아야 한다)
CITED, CITED2 = "a1b2c3d4e5f6a7b8:A002:P001", "a1b2c3d4e5f6a7b8:A003:P001"


def as_dict(search_result):
    return json.loads(search_result.model_dump_json(by_alias=True))


def found_law(*chunk_ids):
    """법령 근거가 있는 검색 응답 (요청 번호를 그래프의 실제 요청과 맞춘다)."""
    payload = response([result(cid) for cid in chunk_ids or (LAW_CHUNK,)],
                       targets={"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "NO_MATCH"})
    return SearchResult.model_validate({**payload, "requestId": REQUEST_ID})


def fake_hop_items(refs, calls):
    """검색기 hop_items 대역: refs(출발 → 인용 조항 목록)를 따라 새 인용 조항만 돌려준다 (exclude는 뺀다)."""
    def hop_items(request, base_ids, exclude=()):
        assert request["searchTargets"] == ["LEGAL_PROVISION"]
        calls.append(list(base_ids))
        found = [t for b in base_ids for t in refs.get(b, []) if t not in set(exclude)]
        return response([result(t) for t in dict.fromkeys(found)],
                        status="FOUND" if found else "NO_MATCH",
                        targets={"LEGAL_PROVISION": "FOUND" if found else "NO_MATCH"})
    return hop_items


def search_by(answers, used):
    def search_with(strategy):
        def search(request):
            used.append(strategy)
            return answers[strategy]
        return search
    return search_with


def test_hop_frontier_skips_already_expanded_and_failed():
    full = as_dict(found_law(LAW_CHUNK, CITED))
    assert hop_frontier(full, []) == [LAW_CHUNK, CITED]
    assert hop_frontier(full, [LAW_CHUNK]) == [CITED]            # 이미 출발점으로 쓴 조항은 다시 안 쓴다
    assert hop_frontier(full, [LAW_CHUNK, CITED]) == []
    assert hop_frontier(as_dict(no_law()), []) == []              # 법령 근거가 없으면 출발점도 없다
    assert hop_frontier({**full, "status": "FAILED"}, []) == []


def test_next_method_hops_from_found_law_and_researches_only_when_no_law():
    policy, full, empty = RetryPolicy(), as_dict(found_law()), as_dict(no_law())
    rule_plan = {**default_plan(LLM_STRATEGY, True), "strategy": RULE_STRATEGY}
    llm_plan = default_plan(LLM_STRATEGY, True)                   # 운영 전략: 처음부터 LLM
    # 법령 근거가 있으면 (운영 전략이어도) 홉으로 더 따라간다
    assert next_method(llm_plan, [], 1, payload=full, policy=policy, hop_available=True) == HOP_METHOD
    assert next_method(llm_plan, [HOP_METHOD], 1, payload=full, policy=policy, hop_available=True,
                       expanded=[LAW_CHUNK]) is None              # 따라갈 조항이 없고 근거도 충분 → 멈춤
    assert next_method(llm_plan, [], 1, payload=full, policy=policy, hop_available=False) is None
    # 법령 근거가 0건이면 홉 출발점이 없으므로 LLM으로 다시 찾는다 (조건은 next_strategy)
    assert next_method(rule_plan, [], 0, payload=empty, policy=policy, hop_available=True) == LLM_STRATEGY
    assert next_method(llm_plan, [], 1, payload=empty, policy=policy, hop_available=True) is None
    assert next_method(default_plan(RULE_STRATEGY, True), [], 0, payload=empty, policy=policy,
                       hop_available=True) is None                # 운영자가 OpenAI를 껐다


def test_hop_node_present_when_hop_and_retry_given():
    nodes = build_review_graph(make_job(), raise_error, unused_judge, planner=lambda job: {},
                               search_with=lambda s: raise_error, retry=RetryPolicy(),
                               hop=lambda job, request, payload, origins: payload).get_graph().nodes
    assert "retry" in nodes and "rescue" not in nodes


def test_production_llm_strategy_hops_twice_through_real_augmenter():
    """retry-v1 결함 재현 방지: 운영 전략으로 법령 근거를 찾았을 때 루프가 실제로 돈다."""
    used, calls, trace, saver, job = [], [], {}, InMemorySaver(), make_job()
    hop = make_hop_augmenter(fake_hop_items({LAW_CHUNK: [CITED], CITED: [CITED2]}, calls))
    completion = evaluate_with_graph(job, lambda request: pytest.fail("search_with를 써야 합니다."), law_judge, AS_OF,
                                     planner=planner_picking(LLM_STRATEGY),
                                     search_with=search_by({LLM_STRATEGY: found_law()}, used),
                                     retry=RetryPolicy(limit=2), hop=hop, checkpointer=saver, trace=trace)
    assert used == [LLM_STRATEGY]                           # 검색은 처음 1회뿐 (OpenAI 추가 없음)
    assert calls == [[LAW_CHUNK], [CITED]]                  # 1회차: 찾은 조항에서, 2회차: 새로 붙은 조항에서
    assert completion["runStatus"] == "SUCCEEDED"
    assert [(e["round"], e["method"], e["added"]) for e in trace["retryLog"]] == [
        (1, HOP_METHOD, [CITED]), (2, HOP_METHOD, [CITED2])]
    assert trace["retryLog"][-1]["legal"] == 3 and trace["openaiCalls"] == 1
    saved = saver.get_tuple(thread_config(job)).checkpoint["channel_values"]
    assert saved["retry_methods"] == [HOP_METHOD, HOP_METHOD]
    assert saved["hop_expanded"] == [LAW_CHUNK, CITED]
    legal = [r["chunkId"] for r in saved["payload"]["results"] if r["evidenceType"] == "LEGAL_PROVISION"]
    assert legal == [LAW_CHUNK, CITED, CITED2]              # 판정 모델에 넘어가는 근거에 인용 조항이 붙었다


def test_hop_stops_when_no_new_provision_even_below_limit():
    calls, trace = [], {}
    hop = make_hop_augmenter(fake_hop_items({LAW_CHUNK: [CITED]}, calls))
    evaluate_with_graph(make_job(), lambda request: found_law(), law_judge, AS_OF,
                        planner=planner_picking(LLM_STRATEGY), search_with=search_by({LLM_STRATEGY: found_law()}, []),
                        retry=RetryPolicy(limit=5), hop=hop, trace=trace)
    assert calls == [[LAW_CHUNK], [CITED]]                  # 2회차에 새 조항이 없어 3회차는 없다
    assert [e["added"] for e in trace["retryLog"]] == [[CITED], []]


def test_hop_does_not_readd_chunks_already_in_payload():
    calls, trace = [], {}
    hop = make_hop_augmenter(fake_hop_items({LAW_CHUNK: [CITED]}, calls))  # 인용 조항이 이미 검색 결과에 있다
    evaluate_with_graph(make_job(), lambda request: found_law(), law_judge, AS_OF,
                        planner=planner_picking(LLM_STRATEGY),
                        search_with=search_by({LLM_STRATEGY: found_law(LAW_CHUNK, CITED)}, []),
                        retry=RetryPolicy(limit=3), hop=hop, trace=trace)
    assert calls == [[LAW_CHUNK, CITED]]                    # 1회차에 둘 다 출발점, 새 조항 없음 → 멈춤
    assert trace["retryLog"][0]["added"] == []


def test_no_law_researches_with_llm_then_hops_from_new_results():
    used, calls, trace = [], [], {}
    hop = make_hop_augmenter(fake_hop_items({LAW_CHUNK: [CITED]}, calls))
    completion = evaluate_with_graph(make_job(), lambda request: pytest.fail("search_with를 써야 합니다."), law_judge,
                                     AS_OF, planner=planner_picking(RULE_STRATEGY),
                                     search_with=search_by({RULE_STRATEGY: no_law(), LLM_STRATEGY: found_law()}, used),
                                     retry=RetryPolicy(limit=2), hop=hop, trace=trace)
    assert used == [RULE_STRATEGY, LLM_STRATEGY]            # 0건 → LLM으로 다시 찾기
    assert calls == [[LAW_CHUNK]]                           # 그다음 새 결과에서 3홉
    assert trace["retryMethods"] == [LLM_STRATEGY, HOP_METHOD]
    assert completion["runStatus"] == "SUCCEEDED"


def test_no_law_with_openai_off_skips_loop_without_calling_hop():
    used, calls, trace = [], [], {}
    hop = make_hop_augmenter(fake_hop_items({}, calls))
    completion = evaluate_with_graph(make_job(), lambda request: no_law(), law_judge, AS_OF,
                                     planner=lambda job: default_plan(RULE_STRATEGY, True),  # llmAllowed=False
                                     search_with=search_by({RULE_STRATEGY: no_law()}, used),
                                     retry=RetryPolicy(), hop=hop, trace=trace)
    assert used == [RULE_STRATEGY] and calls == []          # 따라갈 조항도, 쓸 수 있는 방법도 없다
    assert trace["retryLog"] == []
    assert completion is not None and "runStatus" in completion


def test_hop_failure_continues_with_prior_payload():
    def boom(job, request, payload, origins):
        raise RuntimeError("Neo4j 장애")

    trace = {}
    completion = evaluate_with_graph(make_job(), lambda request: found_law(), law_judge, AS_OF,
                                     planner=planner_picking(LLM_STRATEGY),
                                     search_with=search_by({LLM_STRATEGY: found_law()}, []),
                                     retry=RetryPolicy(), hop=boom, trace=trace)
    assert completion["runStatus"] == "SUCCEEDED"           # 장애여도 처음 결과로 판정한다
    assert [e["added"] for e in trace["retryLog"]] == [[]]   # 출발점은 썼으므로 같은 조항에서 다시 돌지 않는다


_REQUEST = {"requestId": "req_001", "searchTargets": ["LEGAL_PROVISION", "REFERENCE_CASE"],
            "topK": {"LEGAL_PROVISION": 10, "REFERENCE_CASE": 10}}


def test_make_hop_augmenter_passes_origins_and_excludes_present_chunks():
    base_payload = response([result(LAW_CHUNK), result("e25157ee2a78cbf1:R005006", "REFERENCE_CASE")],
                            targets={"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "FOUND"})
    seen = {}

    def hop_items(request, base_ids, exclude=()):
        seen.update(base=list(base_ids), exclude=list(exclude), targets=request["searchTargets"])
        return response([result(CITED)], targets={"LEGAL_PROVISION": "FOUND"})

    merged = make_hop_augmenter(hop_items)(make_job(), _REQUEST, base_payload, [LAW_CHUNK])
    assert seen == {"base": [LAW_CHUNK], "exclude": [LAW_CHUNK, "e25157ee2a78cbf1:R005006"],
                    "targets": ["LEGAL_PROVISION"]}
    assert [r["chunkId"] for r in merged["results"]][-1] == CITED   # 기존 순서 뒤에 붙는다


def test_hop_augmenter_skips_lookup_without_origins():
    augment = make_hop_augmenter(lambda *a, **k: pytest.fail("출발 조항이 없으면 부르지 않는다"))
    full = response([result(LAW_CHUNK)], targets={"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "NO_MATCH"})
    assert augment(make_job(), _REQUEST, full, []) == full


def test_hop_augmenter_keeps_payload_on_failure():
    def boom(request, base_ids, exclude=()):
        raise RuntimeError("Neo4j 장애")

    full = response([result(LAW_CHUNK)], targets={"LEGAL_PROVISION": "FOUND", "REFERENCE_CASE": "NO_MATCH"})
    assert make_hop_augmenter(boom)(make_job(), _REQUEST, full, [LAW_CHUNK]) == full  # 장애면 처음 결과 그대로


def test_retry_search_failure_continues_with_prior_payload():
    def search_with(strategy):
        def search(request):
            if strategy == LLM_STRATEGY:
                raise RuntimeError("LLM 검색 실패")    # 다시 찾기만 실패한다
            return no_law()                             # 첫 검색은 성공하되 법령 0건
        return search

    completion = evaluate_with_graph(make_job(), lambda request: pytest.fail("search_with를 써야 합니다."), law_judge,
                                     AS_OF, planner=planner_picking(RULE_STRATEGY), search_with=search_with,
                                     retry=RetryPolicy())
    assert completion is not None and "runStatus" in completion  # 다시 찾기가 실패해도 처음 결과로 판정한다


# ── 검색기 hop_items (실제 함수, 그래프만 대역) ─────────────────────

from src.retrieval.graph_expansion import GraphLink  # noqa: E402
from test_annex_item_lookup import HEAD, ITEM_A, ITEM_B, annex_adapter, req  # noqa: E402,F401 - fixture 재사용


class ReferenceGraph:
    """REFERENCES 조회만 하는 그래프 대역. 받은 출발 조항을 기록한다."""

    def __init__(self, links):
        self.links, self.asked = links, []

    def referenced_provisions(self, chunk_ids):
        self.asked.append(list(chunk_ids))
        return [link for link in self.links if link.origin_chunk_id in chunk_ids]


def test_hop_items_returns_verified_cited_provision_with_reference_path(annex_adapter):
    service, out = annex_adapter
    service.graph = ReferenceGraph([GraphLink(HEAD, ITEM_A, "제2조 각 호")])
    found = service.hop_items(req(out.name), [HEAD])
    assert found.status == "FOUND" and [r.chunkId for r in found.results] == [ITEM_A]
    item = found.results[0]
    assert item.supportingSources[0].chunkId == HEAD
    steps = item.evidencePaths[0].steps
    assert (steps[0].kind, steps[0].id) == ("CHUNK", HEAD) and (steps[-1].kind, steps[-1].id) == ("CHUNK", ITEM_A)
    assert any(s.kind == "RELATION" and s.id == "REFERENCES" for s in steps)  # 화면 근거 경로에 3홉이 보인다


def test_hop_items_skips_excluded_chunks_and_handles_missing_graph(annex_adapter):
    service, out = annex_adapter
    service.graph = ReferenceGraph([GraphLink(HEAD, ITEM_A, "제2조"), GraphLink(HEAD, ITEM_B, "제3조")])
    found = service.hop_items(req(out.name), [HEAD], exclude=[ITEM_A])   # 이미 응답에 있는 조항은 빼고
    assert [r.chunkId for r in found.results] == [ITEM_B]
    assert service.hop_items(req(out.name), [HEAD], exclude=[ITEM_A, ITEM_B]).status == "NO_MATCH"
    service.graph = None
    assert service.hop_items(req(out.name), [HEAD]).status == "NO_MATCH"  # 그래프가 없어도 실패가 아니다


def test_scope_list_filter_requires_distinct_origins_and_explicit_scope_heading():
    from src.retrieval.search_evidence import _hop_scope_list_ids

    parent = "d:A002"
    candidate = parent + ":I001"
    chunks = {
        parent: {"document_id": "d", "text": "제2조(적용 대상) 다음 각 호의 사항을 말한다."},
        candidate: {"document_id": "d", "text": "1. 표시 사항"},
    }
    duplicate = [GraphLink("x:1", candidate, "ref"), GraphLink("x:1", candidate, "ref")]
    common = duplicate + [GraphLink("x:2", candidate, "ref")]
    assert _hop_scope_list_ids(duplicate, chunks) == set()
    assert _hop_scope_list_ids(common, chunks) == {candidate}
    chunks[parent]["text"] = "제2조(위반행위) 다음 각 호의 사항을 금지한다."
    assert _hop_scope_list_ids(common, chunks) == set()
    del chunks[parent]
    assert _hop_scope_list_ids(common, chunks) == set()


@pytest.mark.parametrize("parent,candidate,expected", [
    ({"document_id": "d", "text": "제2조(적용 대상) 다음 각 호의 대상을 말한다."}, {"document_id": "d"}, True),
    ({"document_id": "other", "text": "제2조(적용 대상) 다음 각 호의 사항을 말한다."}, {"document_id": "d"}, False),
    ({"document_id": "d", "text": "제2조(적용 대상) 이 법에 따른다."}, {"document_id": "d"}, False),
    ({"document_id": "d", "text": "제2조(위반행위) 다음 각 호의 대상을 말한다."}, {"document_id": "d"}, False),
])
def test_scope_list_filter_requires_matching_parent_and_both_text_markers(parent, candidate, expected):
    from src.retrieval.search_evidence import _hop_scope_list_ids

    cid = "d:A002:I001"
    chunks = {"d:A002": parent, cid: candidate}
    links = [GraphLink("x:1", cid, "ref"), GraphLink("x:2", cid, "ref")]
    assert (cid in _hop_scope_list_ids(links, chunks)) is expected


def test_scope_list_filter_keeps_candidate_when_parent_or_candidate_is_missing():
    from src.retrieval.search_evidence import _hop_scope_list_ids

    cid = "d:A002:I001"
    links = [GraphLink("x:1", cid, "ref"), GraphLink("x:2", cid, "ref")]
    assert _hop_scope_list_ids(links, {"d:A002": {"document_id": "d", "text": "제2조(대상) 다음 각 호의 사항"}}) == set()
    assert _hop_scope_list_ids(links, {cid: {"document_id": "d"}}) == set()


def test_hop_filter_does_not_change_default_or_consume_origin_cap(annex_adapter, monkeypatch):
    service, out = annex_adapter
    import src.retrieval.search_evidence as adapter
    from test_annex_item_lookup import OTHER_HO

    links = [GraphLink(HEAD, ITEM_A, "ref"), GraphLink(ITEM_B, ITEM_A, "ref"),
             GraphLink(HEAD, OTHER_HO, "ref")]
    service.graph = ReferenceGraph(links)
    monkeypatch.setattr(adapter, "HOP_REF_CAP", 1)
    monkeypatch.setattr(adapter, "_hop_scope_list_ids", lambda links, chunks: {ITEM_A})
    assert [r.chunkId for r in service.hop_items(req(out.name), [HEAD, ITEM_B]).results] == [ITEM_A]
    assert [r.chunkId for r in service.hop_items(req(out.name), [HEAD, ITEM_B], filter_hubs=True).results] == [OTHER_HO]
