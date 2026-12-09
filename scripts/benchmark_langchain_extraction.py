"""Compare the pre-LangChain SDK call with current LCEL on identical prompts.

The gold-llm dataset scores raw LLM output against approved development labels.
Raw model responses, source text, and credentials are never written to the output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv
from openai import OpenAI
from langchain_openai import ChatOpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_extraction.llm_chain import LangChainLLM
from src.data_extraction.llm_ner_re import LLMExtraction, SYSTEM_PROMPT, build_user_prompt
from scripts.evaluate_extraction_quality import match_entities, match_relations, prf
SAMPLES = (
    ("functional_claim", "홍삼은 면역력 증진에 도움을 줄 수 있음으로 표시할 수 있다."),
    ("advertising_example", "'질병 예방'이라는 표현으로 일반식품을 광고하였다."),
)
SYNTHETIC_GOLD = (
    ("S01", "원료 홍삼의 인정 기능성은 '면역력 증진에 도움을 줄 수 있음'이다.",
     {"entities": [["Ingredient", "홍삼"], ["FunctionalClaim", "면역력 증진에 도움을 줄 수 있음"]],
      "relationships": [["Ingredient", "홍삼", "HAS_CLAIM", "FunctionalClaim", "면역력 증진에 도움을 줄 수 있음"]]}),
    ("S02", "광고 문구 '치매 예방'을 사용했다.",
     {"entities": [["AdvertisementClaim", "치매 예방"]], "relationships": []}),
    ("S03", "식품위생법 제4조를 확인한다.",
     {"entities": [["LegalDocument", "식품위생법"], ["LegalProvision", "제4조"]],
      "relationships": [["LegalProvision", "제4조", "PART_OF", "LegalDocument", "식품위생법"]]}),
    ("S04", "섭취 시 주의사항: 임산부는 섭취를 피할 것.",
     {"entities": [], "relationships": []}),
    ("S05", "제품 '새봄차'는 원료 보리를 포함한다.",
     {"entities": [["Product", "새봄차"], ["Ingredient", "보리"]],
      "relationships": [["Product", "새봄차", "CONTAINS", "Ingredient", "보리"]]}),
    ("S06", "광고 문구 '암 치료'를 제시하였다.",
     {"entities": [["AdvertisementClaim", "암 치료"]], "relationships": []}),
)
GOLD_PATH = ROOT / "data/data_extraction/extraction_gold_v1.jsonl"


def gold_samples() -> list[tuple[str, str, dict]]:
    samples = []
    for line in GOLD_PATH.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if (rec["route"], rec["reviewStatus"]) != ("llm_nerre", "APPROVED"):
            continue
        entities = rec["entities"]
        alt = {e["mentionId"]: f"{e['text']}|{e['normalizedText']}" for e in entities}
        etype = {e["mentionId"]: e["entityType"] for e in entities}
        gold = {
            "entities": [[e["entityType"], alt[e["mentionId"]]] for e in entities],
            "relationships": [[etype[r["subjectMentionId"]], alt[r["subjectMentionId"]], r["predicate"],
                               etype[r["objectMentionId"]], alt[r["objectMentionId"]]] for r in rec["relationships"]],
        }
        samples.append((rec["id"], rec["inputText"], gold))
    return samples


def score_gold(result: LLMExtraction, gold: dict) -> dict:
    pred_e = [(e.entity_type, e.mention) for e in result.entities]
    by_id = {e.temp_id: e for e in result.entities}
    pred_r = [(by_id[r.subject].entity_type, by_id[r.subject].mention, r.predicate,
               by_id[r.object].entity_type, by_id[r.object].mention)
              for r in result.relationships if r.subject in by_id and r.object in by_id]
    hit_e, _ = match_entities(pred_e, gold["entities"])
    hit_r, _ = match_relations(pred_r, gold["relationships"])
    return {"entity_tp": len(hit_e), "entity_pred": len(pred_e), "entity_gold": len(gold["entities"]),
            "relation_tp": len(hit_r), "relation_pred": len(pred_r), "relation_gold": len(gold["relationships"])}


def mock_transport(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    prompt = body["messages"][-1]["content"]
    mention = "홍삼" if "홍삼" in prompt else "질병 예방"
    content = json.dumps({"entities": [{"temp_id": "e1", "entity_type": "Ingredient" if mention == "홍삼" else "AdvertisementClaim",
                                        "mention": mention, "evidence_quote": mention}], "relationships": []}, ensure_ascii=False)
    return httpx.Response(200, json={"id": "mock-fixed", "object": "chat.completion", "created": 1,
                                     "model": "mock-fixed", "choices": [{"index": 0, "finish_reason": "stop",
                                                                       "message": {"role": "assistant", "content": content}}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130}})


def summarize(model_result: LLMExtraction, source_text: str) -> dict:
    data = model_result.model_dump(mode="json")
    quotes = [e.evidence_quote for e in model_result.entities] + [r.evidence_quote for r in model_result.relationships]
    return {
        "entity_count": len(model_result.entities),
        "relationship_count": len(model_result.relationships),
        "nonempty_quotes": sum(bool(q) for q in quotes),
        "quotes_in_source": sum(bool(q) and q in source_text for q in quotes),
        "output_sha256": hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--mode", choices=("live", "mock"), default="mock")
    ap.add_argument("--dataset", choices=("examples", "synthetic-gold", "gold-llm"), default="examples")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    if args.repeats < 1:
        ap.error("--repeats must be positive")
    if args.mode == "mock" and args.dataset != "examples":
        ap.error("mock mode supports only the examples dataset")
    samples = (gold_samples() if args.dataset == "gold-llm" else
               list(SYNTHETIC_GOLD) if args.dataset == "synthetic-gold" else
               [(sid, txt, None) for sid, txt in SAMPLES])
    load_dotenv(ROOT / ".env", override=False)
    model = (os.getenv("OPENAI_MODEL") or "gpt-4o-mini") if args.mode == "live" else "mock-fixed"
    if args.mode == "mock":
        http_client = httpx.Client(transport=httpx.MockTransport(mock_transport))
        sdk = OpenAI(api_key="mock", base_url="http://mock.local/v1", http_client=http_client, max_retries=0)
        chat = ChatOpenAI(model=model, api_key="mock", base_url="http://mock.local/v1",
                          http_client=http_client, temperature=0, max_retries=0)
    else:
        sdk = OpenAI(max_retries=0, timeout=60)
        chat = ChatOpenAI(model=model, temperature=0, max_retries=0, timeout=60)
    lc = LangChainLLM(chat)
    records = []
    for repeat in range(args.repeats):
        for sample_id, source_text, gold in samples:
            # Alternate order to reduce first-call and transient network bias.
            for method in (("sdk", "langchain") if repeat % 2 == 0 else ("langchain", "sdk")):
                user_prompt = build_user_prompt(source_text)
                start = time.perf_counter()
                row = {"repeat": repeat + 1, "sample_id": sample_id, "method": method}
                try:
                    if method == "sdk":
                        response = sdk.chat.completions.create(
                            model=model, temperature=0, response_format={"type": "json_object"},
                            messages=[{"role": "system", "content": SYSTEM_PROMPT},
                                      {"role": "user", "content": user_prompt}],
                        )
                        parsed = LLMExtraction.model_validate_json(response.choices[0].message.content or "{}")
                        usage = response.usage
                        row["input_tokens"] = usage.prompt_tokens if usage else None
                        row["output_tokens"] = usage.completion_tokens if usage else None
                    else:
                        before = dict(lc.usage)
                        parsed = lc.invoke(SYSTEM_PROMPT, user_prompt, LLMExtraction)
                        row["input_tokens"] = lc.usage["prompt_tokens"] - before.get("prompt_tokens", 0)
                        row["output_tokens"] = lc.usage["completion_tokens"] - before.get("completion_tokens", 0)
                    row.update(summarize(parsed, source_text))
                    if gold is not None:
                        row.update(score_gold(parsed, gold))
                    row["status"] = "PASS"
                except Exception as exc:
                    row["status"] = "ERROR"
                    row["error_type"] = type(exc).__name__
                row["seconds"] = round(time.perf_counter() - start, 4)
                records.append(row)
                print(f"{method} {sample_id} repeat={repeat + 1} {row['status']} {row['seconds']}s", flush=True)
    summary = {}
    for method in ("sdk", "langchain"):
        rows = [r for r in records if r["method"] == method]
        ok = [r for r in rows if r["status"] == "PASS"]
        times = [r["seconds"] for r in ok]
        summary[method] = {
            "calls": len(rows), "schema_pass": len(ok),
            "latency_median_s": round(statistics.median(times), 4) if times else None,
            "latency_p95_s": round(sorted(times)[int(.95 * (len(times) - 1))], 4) if times else None,
            "input_tokens": sum(r["input_tokens"] or 0 for r in ok),
            "output_tokens": sum(r["output_tokens"] or 0 for r in ok),
            "quotes_in_source": sum(r["quotes_in_source"] for r in ok),
            "nonempty_quotes": sum(r["nonempty_quotes"] for r in ok),
        }
        if args.dataset in {"gold-llm", "synthetic-gold"}:
            summary[method]["entity"] = prf(sum(r["entity_tp"] for r in ok), sum(r["entity_pred"] for r in ok),
                                             sum(r["entity_gold"] for r in ok))
            summary[method]["relation"] = prf(sum(r["relation_tp"] for r in ok), sum(r["relation_pred"] for r in ok),
                                               sum(r["relation_gold"] for r in ok))
    pairs = []
    for repeat in range(1, args.repeats + 1):
        for sample_id, _, _ in samples:
            a = next(r for r in records if (r["repeat"], r["sample_id"], r["method"]) == (repeat, sample_id, "sdk"))
            b = next(r for r in records if (r["repeat"], r["sample_id"], r["method"]) == (repeat, sample_id, "langchain"))
            pairs.append({"repeat": repeat, "sample_id": sample_id,
                          "same_parsed_output": a.get("output_sha256") == b.get("output_sha256") if a["status"] == b["status"] == "PASS" else None})
    result = {"measured_at_utc": datetime.now(timezone.utc).isoformat(), "mode": args.mode,
              "dataset": args.dataset, "sample_count": len(samples),
              "gold_sha256": hashlib.sha256(GOLD_PATH.read_bytes()).hexdigest() if args.dataset == "gold-llm" else None,
              "model": model,
              "conditions": {"temperature": 0, "response_format": "json_object", "max_retries": 0,
                             "prompt": "same SYSTEM_PROMPT and build_user_prompt", "repeats": args.repeats,
                             "scope": "raw LLM extraction and Pydantic parsing; no Neo4j loading or postprocessing",
                             "mock_usage_tokens": args.mode == "mock"},
              "summary": summary, "pairs": pairs, "calls": records}
    suffix = "_gold" if args.dataset == "gold-llm" else "_synthetic" if args.dataset == "synthetic-gold" else ""
    output = args.output or ROOT / f"docs/experiments/langchain_sdk_{args.mode}{suffix}_2026-12-09.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"saved {output}")


if __name__ == "__main__":
    main()
