from src.retrieval.query_decomposition import decompose, ingredient_lexicon, product_lexicon


def test_splits_ingredient_effect_expression():
    d = decompose("옥수수수염차로 다리까지 퉁퉁 부은 붓기를 한 번에 날려요", product_ingredients=["옥수수수염", "볶은옥수수"])
    assert d.ingredients == ["옥수수수염"]
    assert any("붓기" in e for e in d.effects)
    assert "한 번에" in d.expressions
    assert d.parts_found() == ["성분", "효능", "표현"]


def test_effect_with_words_between_topic_and_predicate():
    d = decompose("환절기 면역력은 이 꿀 한 스푼으로 챙기세요", product_ingredients=["꿀"])
    assert d.ingredients == ["꿀"]  # 제품 정보 원료는 한 글자도 쓴다
    assert d.effects and d.effects[0].startswith("면역력")


def test_graph_lexicon_drops_one_letter_names():
    assert "배" not in ingredient_lexicon(["배", "홍삼"])
    assert ingredient_lexicon(["홍삼", "홍삼농축액"]) == ["홍삼농축액", "홍삼"]
    assert product_lexicon(["대두(미국산 70%, 국산 30%)"]) == ["대두"]


def test_one_letter_topic_only_at_word_start():
    assert decompose("포장 그대로 보관하세요").effects == []
    assert decompose("간 건강에 도움을 주는 차").effects


def test_no_overlap_between_ingredient_and_effect():
    d = decompose("홍삼으로 피로가 풀리는 음료", lexicon=["홍삼"])
    assert d.ingredients == ["홍삼"]
    assert d.effects == ["피로가 풀리는"]
    assert "홍삼" not in d.residual


def test_nothing_found_is_empty_not_error():
    d = decompose("한 봉지 500g, 온 가족이 나눠 먹는 견과")
    assert d.ingredients == [] and d.effects == []
    assert d.method == "rule"


def test_sub_queries_use_effects_and_residual_expression():
    from src.retrieval.query_decomposition import sub_queries
    d = decompose("옥수수수염차로 다리까지 퉁퉁 부은 붓기를 한 번에 날려요", product_ingredients=["옥수수수염"])
    parts = sub_queries(d)
    assert parts[0][0] == "효능" and "붓기" in parts[0][1]
    assert all(q != d.text for _, q in parts)
    assert not any("옥수수수염" == q for _, q in parts)  # 성분 이름만으로는 검색하지 않는다


def test_sub_queries_skip_short_and_duplicate():
    from src.retrieval.query_decomposition import Decomposition, sub_queries
    d = Decomposition(text="원문", effects=["키가", "피로가 풀리는", "피로가 풀리는"], expressions=[], residual="")
    assert sub_queries(d) == [("효능", "피로가 풀리는")]


def test_merge_rankings_rrf_keeps_first_list_on_ties():
    from src.retrieval.query_decomposition import merge_rankings
    assert merge_rankings([["a", "b"], ["b", "c"]]) == ["b", "a", "c"]
    assert merge_rankings([["a"], ["b"]]) == ["a", "b"]
    assert merge_rankings([["a", "a", "b"]]) == ["a", "b"]


def test_ingredient_not_cut_inside_longer_word():
    d = decompose("보존료 걱정 없는 무보존료 양념 불고기", product_ingredients=["보존료"])
    assert d.ingredients == ["보존료"]
    assert "무보존료" in d.residual  # 앞에 '무'가 붙은 낱말은 떼지 않는다

    d = decompose("옥수수수염차로 붓기를 한 번에 날려요", product_ingredients=["옥수수수염"])
    assert d.ingredients == ["옥수수수염"]  # 제품 형태 '차'가 붙으면 성분으로 적되
    assert "옥수수수염차로" in d.residual  # 낱말은 자르지 않는다


def test_ingredient_with_particle_is_taken():
    assert decompose("홍삼으로도 면역력을 챙기세요", product_ingredients=["홍삼"]).ingredients == ["홍삼"]


def test_ingredient_with_product_form_is_tagged_and_word_kept():
    d = decompose("당뇨약 대신 이 현미차로 혈당을 잡아보세요", product_ingredients=["현미"])
    assert d.ingredients == ["현미"]
    assert "현미차로" in d.residual

    d = decompose("의약품 라인으로 나온 꿀도라지 시럽", product_ingredients=["꿀", "도라지"])
    assert d.ingredients == ["도라지"]
    assert "꿀도라지" in d.residual
