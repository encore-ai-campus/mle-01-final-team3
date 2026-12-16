from scripts.answer_reliability import aggregate, has_chain, hop_kind, markdown_table, score_row

ANNEX = "law:aaa:B001:R004"
ANNEX_WIDE = "law:aaa:B001:R002"
ITEM = "law:bbb:A008:P001:I001"
CODES = {ANNEX: ["1-나"], ANNEX_WIDE: ["1-가", "1-나"], ITEM: ["1-가", "1-나"]}


def _row(gold_decision, gold_code, decision, code, cited, *, citable=(ANNEX, ANNEX_WIDE, ITEM), retrieved=True):
    return {
        "id": "x",
        "gold": {"decision": gold_decision, "violationCode": gold_code},
        "prediction": None if decision is None else
        {"decision": decision, "violationCode": code, "evidenceIds": list(cited)},
        "valid": decision is not None,
        "citableEvidenceIds": list(citable),
        "citableEvidenceCodes": {key: value for key, value in CODES.items() if key in citable},
        "goldEvidenceRetrieved": retrieved,
    }


def test_hop_kind_uses_structure_not_document_hash():
    assert hop_kind(ANNEX) == "ANNEX_ROW"
    assert hop_kind(ITEM) == "ARTICLE_ITEM"
    assert hop_kind("law:ccc:A008") == "ARTICLE"
    assert hop_kind("case:f32:PG031:S0057") == "CASE"


def test_chain_needs_both_hops_allowing_the_code():
    assert has_chain([ANNEX, ITEM], "1-나", CODES)
    assert not has_chain([ANNEX], "1-나", CODES)
    assert not has_chain([ANNEX, ITEM], "5-가", CODES)


def test_correct_answer_with_supporting_citation_is_grounded_and_specific():
    scored = score_row(_row("UNSUITABLE", "1-나", "UNSUITABLE", "1-나", [ANNEX, ITEM]))
    assert scored["bucket"] == "CORRECT_CODE" and scored["grounded"]
    assert scored["specificCitation"] and scored["chainCited"]


def test_right_code_without_supporting_citation_counts_as_lucky():
    scored = score_row(_row("UNSUITABLE", "1-나", "UNSUITABLE", "1-나", ["law:zzz:B009:R001"]))
    assert scored["bucket"] == "CORRECT_CODE" and not scored["grounded"]
    assert scored["fabricatedCitations"] == ["law:zzz:B009:R001"]


def test_fabricated_citation_spoils_grounding_even_beside_a_good_one():
    scored = score_row(_row("UNSUITABLE", "1-나", "UNSUITABLE", "1-나", [ANNEX, "law:zzz:B009:R001"]))
    assert not scored["grounded"]


def test_wrong_code_and_false_alarm_keep_their_grounding_flag():
    scored = score_row(_row("UNSUITABLE", "1-나", "UNSUITABLE", "1-가", [ANNEX_WIDE]))
    assert scored["bucket"] == "WRONG_CODE" and scored["grounded"]
    assert not scored["specificCitation"]
    alarm = score_row(_row("SUITABLE", None, "UNSUITABLE", "1-나", [ANNEX]))
    assert alarm["bucket"] == "FALSE_ALARM" and alarm["grounded"]


def test_suitable_and_invalid_buckets():
    assert score_row(_row("SUITABLE", None, "SUITABLE", None, []))["bucket"] == "SUITABLE_CORRECT"
    assert score_row(_row("UNSUITABLE", "1-나", "SUITABLE", None, []))["bucket"] == "MISSED_VIOLATION"
    assert score_row(_row("UNSUITABLE", "1-나", None, None, []))["bucket"] == "INVALID"


def test_aggregate_splits_accuracy_by_whether_gold_evidence_was_retrieved():
    rows = [
        score_row(_row("UNSUITABLE", "1-나", "UNSUITABLE", "1-나", [ANNEX, ITEM])),
        score_row(_row("UNSUITABLE", "1-나", "UNSUITABLE", "1-가", [ANNEX_WIDE], citable=(ANNEX_WIDE,),
                       retrieved=False)),
        score_row(_row("SUITABLE", None, "SUITABLE", None, [])),
        score_row(_row("SUITABLE", None, None, None, [])),
    ]
    summary = aggregate(rows)
    assert summary["samples"] == 4
    assert summary["reliableAnswerRate"] == 0.5
    assert summary["groundedAssertionRate"] == 1.0
    assert summary["luckyCorrectRate"] == 0.0
    assert summary["falseAlarmRate"] == 0.0
    assert summary["codeAccuracyWhenGoldRetrieved"] == 1.0
    assert summary["codeAccuracyWhenGoldMissing"] == 0.0
    assert summary["goldChainAvailableRate"] == 0.5
    assert summary["buckets"]["INVALID"] == 1
    assert "CORRECT_CODE" in markdown_table({"run": summary})
