from types import SimpleNamespace

from scripts.diagnose_annex1_recall import observed_stages


def test_observed_stages_use_returned_law_without_searching_again():
    laws = [SimpleNamespace(chunk_id="law:a"), SimpleNamespace(chunk_id="law:b")]
    result = observed_stages(laws, ["law:b", "law:missing"])
    assert result["gold"] == {"law:b": {"final": 2}, "law:missing": {"final": None}}
    assert result["final_top"] == [{"chunk_id": "law:a"}, {"chunk_id": "law:b"}]
