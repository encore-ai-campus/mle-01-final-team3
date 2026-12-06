import importlib.util
import json
from pathlib import Path

from src.data_extraction import llm_verify as LV

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("lvx", ROOT / "scripts" / "llm_verify_cot_experiment.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)

SRC = "▶ '면역력 강화', '제품명' 등으로 광고"
CANDS = ["면역력 강화", "제품명", "항산화"]


def test_e0_is_operating_prompt_and_e1_shares_rules():
    assert X.PROMPTS["E0"]["text"] == LV.SYSTEM_PROMPT
    e1 = X.PROMPTS["E1"]["text"]
    assert e1.startswith(X._e0_body()) and "①" in e1 and "③" in e1
    assert e1 != LV.SYSTEM_PROMPT


def test_raw_rows_keep_rejects_missing_and_unknown():
    out = json.dumps({"verdicts": [
        {"candidate": "면역력 강화", "reason": "①있음", "verdict": "keep", "normalized_value": None},
        {"candidate": "제품명", "reason": "①있음 ②틀 단어", "verdict": "reject", "normalized_value": None},
        {"candidate": "없는말", "reason": "", "verdict": "keep", "normalized_value": None}]}, ensure_ascii=False)
    parsed = X.parse_response(out)
    rows, extra = X.raw_candidate_rows(CANDS, parsed.verdicts, SRC)
    by = {r["candidate"]: r for r in rows}
    assert by["제품명"]["verdict"] == "reject" and by["제품명"]["pipeline_outcome"] == "removed"
    assert by["항산화"]["returned"] is False
    assert extra["unknown_candidate_verdicts"][0]["candidate"] == "없는말"
    assert X._key_order_reason_first(out) is True


def test_score_counts_false_reject_and_wrong_keep():
    raw = [{"sample_id": "S1", "chunk_id": "c1", "n_candidates": 3, "input_tokens": 10, "output_tokens": 5,
            "latency_s": 1.0, "error": None, "_source_text": SRC, "candidates": [
                {"candidate_index": 1, "candidate": "면역력 강화", "returned": True, "verdict": "reject",
                 "normalized_value": None, "reason": "x"},
                {"candidate_index": 2, "candidate": "제품명", "returned": True, "verdict": "keep",
                 "normalized_value": None, "reason": "y"},
                {"candidate_index": 3, "candidate": "항산화", "returned": True, "verdict": "normalize",
                 "normalized_value": "항산화 효과", "reason": "z"}]}]
    gold = {("S1", 1): {"human_verdict": "keep"}, ("S1", 2): {"human_verdict": "reject"},
            ("S1", 3): {"human_verdict": "keep"}}
    m = X.score_condition(raw, gold, None, None)
    assert m["accuracy"] == {"numerator": 0, "denominator": 3, "value": 0.0}
    assert m["false_reject_of_ad_copy"]["count"] == 1
    assert m["wrong_keep_or_normalize_of_non_ad"]["count"] == 1
    assert m["normalize_out_of_source"]["count"] == 1
    assert m["cost"]["usd"] is None


def test_mock_run_preserves_final_contract(tmp_path):
    inp = ROOT / "data/data_evaluation/cot_react/llm_verify/inputs/llm_verify_input_gold_ocr6.jsonl"
    items = X.load_jsonl(inp)[:1]
    raw, final, summ = X.run_condition("E1", items, X.mock_call_fn, "sha", "mock")
    assert summ["calls"] == 1 and not summ.get("errors")
    claims = [e for e in final[0]["entities"] if e["entity_type"] == "AdvertisementClaim"]
    assert claims and all(e["review_status"] == "pending" for e in claims)
