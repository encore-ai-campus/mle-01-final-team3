from src.retrieval.decomposition_check import _dangling, check, content_tokens, summarize_checks
from src.retrieval.query_decomposition import Decomposition, decompose


def test_stitched_residual_is_flagged():
    d = decompose("매일 아침 이 차 한 잔이면 감기 걱정 없이 겨울을 보낼 수 있어요")
    result = check(d)
    assert any("없이 겨울을" in q for q in result["stitched"])  # '감기 걱정'을 빼고 이어 붙인 표현 질의


def test_missing_content_word_lowers_coverage():
    d = Decomposition(text="엄마들의 감사 후기가 증명합니다 키가 쑥쑥", effects=["키가 쑥쑥"])
    result = check(d)
    assert "후기" in result["missingTokens"]  # 효능만 부분 질의로 남고 체험기 표현은 빠짐
    assert result["contentCoverage"] < 1.0


def test_dangling_shapes():
    assert _dangling("속쓰림이 올라올")
    assert _dangling("피로가 풀리는")
    assert not _dangling("붓기를 한 번에 날려요")
    assert not _dangling("위염도 말끔히 낫습니다")
    assert not _dangling("")


def test_content_tokens_strip_particles_and_stopwords():
    assert content_tokens("면역력은 이 꿀 한 스푼으로 챙기세요") == ["면역력", "스푼", "챙기세"]


def test_no_sub_queries_is_reported():
    result = check(Decomposition(text="고객 만족도 1위 주스"))
    assert result["hasSubQueries"] is False
    assert summarize_checks([{"check": result}])["casesWithSubQueries"] == 0
