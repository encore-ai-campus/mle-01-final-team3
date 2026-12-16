import json

from scripts.build_grouped_condition import grouped_rows
from src.supervisor.evidence_grouping import group_by_code, hop_kind
from src.supervisor.experiment_options import PROMPT_VARIANTS, apply_prompt_variant
from src.supervisor.fixed_review import narrow_schema, relax_text_pattern, Prediction

HEAD = {"id": "law:a:B001:R002", "kind": "LAW", "reference": "별표 1 제1호", "allowedCodes": ["1-가", "1-나"]}
ROW = {"id": "law:a:B001:R004", "kind": "LAW", "reference": "별표 1 제1호 나목", "allowedCodes": ["1-나"]}
ITEM = {"id": "law:b:A008:P001:I005", "kind": "LAW", "reference": "제8조 제1항 제5호", "allowedCodes": ["5-가", "5-나"]}
ITEM1 = {"id": "law:b:A008:P001:I001", "kind": "LAW", "reference": "제8조 제1항 제1호", "allowedCodes": ["1-가", "1-나"]}
CASE = {"id": "case:c:PG031:S0057", "kind": "CASE", "reference": None, "allowedCodes": []}
NO_REF = {"id": "law:a:B001:R099", "kind": "LAW", "reference": None, "allowedCodes": ["9-가"]}


def _messages(evidence):
    request = {"sentenceId": "s1", "text": "알러지 개선", "evidence": evidence}
    return [{"role": "system", "content": "SYS"}, {"role": "user", "content": json.dumps(request, ensure_ascii=False)}]


def test_hop_kind():
    assert hop_kind(ROW["id"]) == "ANNEX_ROW"
    assert hop_kind(ITEM["id"]) == "ARTICLE_ITEM"
    assert hop_kind("law:b:A008") == "ARTICLE"
    assert hop_kind(CASE["id"]) == "CASE"


ROW5 = {"id": "law:a:B001:R025", "kind": "LAW", "reference": "별표 1 제5호 나목", "allowedCodes": ["5-나"]}


def test_only_codes_with_specific_evidence_become_candidates():
    grouped = group_by_code([ITEM, ROW5, HEAD, CASE, NO_REF, ROW, ITEM1])
    candidates = grouped["codeCandidates"]
    # both have two steps, so search order decides: 5-나 first appears with ITEM (rank 0)
    assert [group["code"] for group in candidates] == ["5-나", "1-나"]
    assert candidates[0]["twoStep"] is True and candidates[0]["lawItems"] == [ITEM["id"]]
    second = candidates[1]
    assert second["specificIds"] == [ROW["id"]] and second["twoStep"] is True
    assert second["annexRows"] == [HEAD["id"], ROW["id"]] and second["lawItems"] == [ITEM1["id"]]
    # broad evidence is listed once per ID, without the codes already covered above
    assert grouped["broadOnly"] == [{"id": ITEM["id"], "codes": ["5-가"]},
                                    {"id": HEAD["id"], "codes": ["1-가"]},
                                    {"id": ITEM1["id"], "codes": ["1-가"]}]
    codes = {g["code"] for g in candidates} | {c for b in grouped["broadOnly"] for c in b["codes"]}
    assert "9-가" not in codes


def test_two_step_code_comes_before_single_step_code():
    candidates = group_by_code([ROW5, ROW, ITEM1])["codeCandidates"]
    assert [group["code"] for group in candidates] == ["1-나", "5-나"]


def test_grouped_codes_match_the_codes_the_schema_allows():
    evidence = [ITEM, HEAD, CASE, NO_REF, ROW]
    schema = narrow_schema(relax_text_pattern(Prediction.model_json_schema()), evidence)
    allowed = {branch["properties"]["violationCode"].get("const") for branch in schema["anyOf"]} - {None}
    grouped = group_by_code(evidence)
    assert allowed == ({group["code"] for group in grouped["codeCandidates"]}
                       | {code for broad in grouped["broadOnly"] for code in broad["codes"]})


def test_grouped_variant_keeps_evidence_and_adds_candidates():
    messages = _messages([HEAD, ROW])
    changed = apply_prompt_variant(messages, "grouped")
    assert "grouped" in PROMPT_VARIANTS
    assert messages[0]["content"] == "SYS"  # original untouched
    request = json.loads(changed[-1]["content"])
    assert request["evidence"] == [HEAD, ROW]
    assert request["codeCandidates"][0]["code"] == "1-나"
    assert request["broadOnly"] == [{"id": HEAD["id"], "codes": ["1-가"]}]
    assert changed[0]["content"].startswith("SYS") and "codeCandidates" in changed[0]["content"]
    assert apply_prompt_variant(messages, "baseline") is messages


def test_condition_rows_change_only_the_prompt():
    rows = [{"prompt": _messages([ROW]), "completion": [{"role": "assistant", "content": "{}"}], "id": "M1"}]
    out = grouped_rows(rows)
    assert out[0]["completion"] == rows[0]["completion"] and out[0]["id"] == "M1"
    assert "codeCandidates" in json.loads(out[0]["prompt"][-1]["content"])
    assert "codeCandidates" not in json.loads(rows[0]["prompt"][-1]["content"])


# linked: exception, reference and proviso links ------------------------------------------------
H3 = {"id": "law:a:B001:R012", "kind": "LAW", "reference": "별표 1 제3호", "allowedCodes": ["3"],
      "excerpt": "3. 「건강기능식품에 관한 법률」 제3조제2호에 따른 기능성. 다만, 다음 각 목은 제외한다."}
EXC3 = {"id": "law:a:B001:R013", "kind": "LAW", "reference": "별표 1 제3호 가목", "allowedCodes": [],
        "excerpt": "가. 영양성분의 기능 및 함량을 나타내는 표시ㆍ광고"}
ROW4D = {"id": "law:a:B001:R020", "kind": "LAW", "reference": "별표 1 제4호 다목", "allowedCodes": ["4-다"],
         "excerpt": "다. 제2조 각 호의 사항을 표시ㆍ광고할 때 사실과 다른 내용으로 표현하는 표시ㆍ광고"}
ART2 = {"id": "law:a:A002:I001", "kind": "LAW", "reference": "제2조 제1호", "allowedCodes": [], "excerpt": "1. 명칭"}
OTHER_ART2 = {"id": "law:z:A002:I001", "kind": "LAW", "reference": "제2조 제1호", "allowedCodes": [], "excerpt": "1."}
ART3 = {"id": "law:a:A003", "kind": "LAW", "reference": "제3조", "allowedCodes": [], "excerpt": "제3조"}
META = {"a:B001:R012": {"annex_no": 1, "annex_item": "3"}, "a:B001:R013": {"annex_no": 1, "annex_item": "3"},
        "a:B001:R020": {"annex_no": 1, "annex_item": "4"}, "a:B001:R004": {"annex_no": 1, "annex_item": "1"}}


def test_cited_articles_skip_other_laws_and_branch_articles():
    from src.supervisor.evidence_grouping import cited_articles

    assert cited_articles("「건강기능식품에 관한 법률」 제3조제2호, 제2조 각 호, 제9조의2") == [2]


def test_linked_ties_exception_reference_and_proviso_to_the_code():
    grouped = group_by_code([H3, EXC3, ROW4D, ART2, OTHER_ART2, ART3], META.get)
    by_code = {candidate["code"]: candidate for candidate in grouped["codeCandidates"]}
    assert by_code["3"]["exceptionIds"] == [EXC3["id"]]
    assert by_code["3"]["provisoInRow"] is True
    assert by_code["3"]["referencedIds"] == []  # 「다른 법률」 제3조 is not this document's 제3조
    assert by_code["4-다"]["referencedIds"] == [ART2["id"]]  # same document only
    assert by_code["4-다"]["provisoInRow"] is False and by_code["4-다"]["exceptionIds"] == []
    assert grouped["unlinkedAnnexRows"] == []


def test_exception_row_without_its_code_is_listed_as_unlinked():
    grouped = group_by_code([ROW, EXC3], META.get)
    assert [candidate["code"] for candidate in grouped["codeCandidates"]] == ["1-나"]
    assert grouped["unlinkedAnnexRows"] == [{"id": EXC3["id"], "annexItem": "3"}]


def test_grouped_output_has_no_link_fields_without_metadata():
    grouped = group_by_code([H3, EXC3])
    assert "unlinkedAnnexRows" not in grouped and "exceptionIds" not in grouped["codeCandidates"][0]


def test_linked_variant_uses_supplied_metadata_and_keeps_evidence():
    messages = _messages([H3, EXC3])
    changed = apply_prompt_variant(messages, "linked", chunk_meta=META.get)
    request = json.loads(changed[-1]["content"])
    assert request["evidence"] == [H3, EXC3]
    assert request["codeCandidates"][0]["exceptionIds"] == [EXC3["id"]]
    assert "exceptionIds" in changed[0]["content"] and "linked" in PROMPT_VARIANTS
