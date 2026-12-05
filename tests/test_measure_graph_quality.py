"""그래프 품질 측정 스크립트의 대상 선택·성능 측정 생략 규칙."""

import scripts.measure_graph_quality as M


class FakeResult(list):
    def single(self):
        return [1]


class FakeSession:
    def __init__(self):
        self.queries = []

    def run(self, query, **params):
        self.queries.append(query)
        if query.startswith("SHOW CONSTRAINTS"):
            return FakeResult([{"name": "chunk_chunk_id_unique"}])
        if query.startswith("SHOW INDEXES"):
            return FakeResult([{"name": "chunk_chunk_id_unique", "type": "RANGE"}])
        if "labels(n)[0] AS l" in query:
            return FakeResult([{"l": "Chunk", "c": 2}])
        if "type(r) AS t" in query:
            return FakeResult([{"t": "HAS_CHUNK", "c": 1}])
        if "MATCH (x:Chunk)" in query:   # 테스트용 CQ
            return FakeResult([{"x": "a"}, {"x": "b"}])
        return FakeResult()


def test_aura_skips_perf_by_default_and_local_measures():
    assert M.parse_args(["--target", "aura"]).skip_perf is True
    assert M.parse_args([]).skip_perf is False
    assert M.parse_args(["--target", "aura", "--no-skip-perf"]).skip_perf is False
    assert M.parse_args(["--skip-perf"]).skip_perf is True


def test_output_paths_keep_kgeval_name_and_separate_other_targets():
    report, plans = M.output_paths("local", "kgeval")
    assert (report.name, plans.name) == ("graph_quality_report.json", "cq_profile_plans.md")
    report, plans = M.output_paths("aura", "9ce17d97")
    assert report.name == "graph_quality_report_aura_9ce17d97.json"
    assert plans.name == "cq_profile_plans_aura_9ce17d97.md"


def test_skip_perf_runs_cq_once_without_profile(tmp_path, monkeypatch):
    (tmp_path / "rcq_01.cypher").write_text("// 청크가 있나\nMATCH (x:Chunk) RETURN x", encoding="utf-8")
    monkeypatch.setattr(M, "REAL_CQ_DIR", tmp_path)
    session = FakeSession()
    report = M.measure(session, repeat=20, perf=False)

    assert not any(q.startswith("PROFILE") for q in session.queries)
    cq_runs = [q for q in session.queries if "MATCH (x:Chunk)" in q]
    assert len(cq_runs) == 2   # 표본 LIMIT 3 + 행 수 1회
    assert report["real_data_cq"] == [{"cq": "rcq_01", "question": "청크가 있나", "rows": 2, "status": "PASS",
                                       "sample_rows": [{"x": "a"}, {"x": "b"}]}]
    assert report["_plans"] == []
    assert report["isolated_nodes"]["by_label"] == {"Chunk": 2}
    assert report["constraints"] == ["chunk_chunk_id_unique"]
