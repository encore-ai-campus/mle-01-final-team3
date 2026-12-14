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


def test_two_step_code_comes_before_single_step_code():
    candidates = group_by_code([ROW5, ROW, ITEM1])["codeCandidates"]
    assert [group["code"] for group in candidates] == ["1-나", "5-나"]
    # broad evidence is listed once per ID, without the codes already covered above
    assert grouped["broadOnly"] == [{"id": ITEM["id"], "codes": ["5-가"]},
                                    {"id": HEAD["id"], "codes": ["1-가"]},
                                    {"id": ITEM1["id"], "codes": ["1-가"]}]
    codes = {g["code"] for g in candidates} | {c for b in grouped["broadOnly"] for c in b["codes"]}
    assert "9-가" not in codes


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
