"""Offline, same-index legal recall experiments. Labels are used only for scoring.

No index is built or modified. All variants reuse the same per-case retrieval
snapshot, so changing a merge rule cannot silently change the candidate pool.
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping
from collections import Counter
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re

from src.retrieval.legal_query_expansion import legal_queries
from src.retrieval.legal_candidate_guard import (
    ANNEX1_R012, GUARD_VERSION, clause_applicable, functional_claim_signal,
    reservation_rejection,
)
from src.retrieval.legal_recall_v8 import hypothesis_queries, narrow_head_ids, narrow_query_heads, preserve_exception
from src.retrieval.product_applicability import RERANK_DEPTH, prioritize
from src.retrieval.search_evidence import (
    JUDGMENT_SLOTS, _legal_citation, citation_specificity, example_ranking,
    initialize_search, reserve_judgment_hits, usable_codes_for_hit,
)
from src.supervisor.violation_codes import load_annex1_codes

def weighted_rrf(rankings: dict[str, list], *, derived_weight: float = 1.0) -> list:
    """Re-rank one frozen candidate pool. Original/example weight stays 1."""
    scores, first = {}, {}
    for name, hits in rankings.items():
        weight = derived_weight if name not in {"original", "examples"} else 1.0
        for rank, hit in enumerate(hits, 1):
            if hit.chunk_id in {h.chunk_id for h in hits[:rank - 1]}:
                raise ValueError(f"duplicate candidate in {name}")
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + weight / (60 + rank)
            first.setdefault(hit.chunk_id, hit)
    ids = sorted(scores, key=lambda cid: (-scores[cid], cid))
    return [replace(first[cid], rank=i, score=scores[cid]) for i, cid in enumerate(ids, 1)]


def is_penalty_row(hit) -> bool:
    title = hit.document_title or ""
    text = hit.text or ""
    return bool(re.search(r"과태료|행정처분|영업정지|과징금", title + " " + text[:180]))


def select_laws(original: list, judgment: list, codes, *, category: str | None = None,
                slots: int = JUDGMENT_SLOTS,
                preserve: bool = True, demote_penalties: bool = False, k: int = 5,
                specific_first_ids=frozenset()) -> list:
    ordered = prioritize(sorted(original, key=lambda h: _legal_citation(h.source_span) is None), category)
    if demote_penalties:
        ordered = sorted(ordered, key=is_penalty_row)
    if not judgment:
        return ordered[:k]
    if preserve:
        return reserve_judgment_hits(ordered, judgment, k=k, slots=slots,
            codes_for_hit=codes, specificity_for_hit=citation_specificity,
            specific_first_ids=specific_first_ids)[0]
    # Replacement experiment: fixed judgment slots; compare its losses to preservation.
    chosen = judgment[:slots]
    seen = {h.chunk_id for h in chosen}
    return (chosen + [h for h in ordered if h.chunk_id not in seen])[:k]


def guarded_selection(original: list, subset: dict[str, list], fused: list, codes,
                      *, ad_text: str, category: str, mode: str) -> tuple[list, dict[str, str]]:
    """Ablate clause condition, claim signal, then general reservation support."""
    if mode not in {"applicability", "r012_signal", "all"}:
        raise ValueError(f"unknown guard mode: {mode}")
    original_ids = {h.chunk_id for h in original}
    subset_top = {h.chunk_id for h in subset["original"][:3]}
    derived_top = {h.chunk_id for name, hits in subset.items()
                   if name not in {"original", "examples"} for h in hits[:3]}
    example_ids = {h.chunk_id for h in subset.get("examples", [])}
    rejected = {}

    def allowed(hit):
        if not clause_applicable(hit, category):
            reason = "product_condition"
        elif (mode != "applicability" and hit.chunk_id == ANNEX1_R012
              and not functional_claim_signal(ad_text, category)):
            reason = "no_functional_claim"
        elif mode == "all":
            reason = reservation_rejection(hit, ad_text, category,
                original_ids=original_ids, subset_original_top3=subset_top,
                derived_top3=derived_top, example_ids=example_ids)
        else:
            reason = None
        if reason:
            rejected[hit.chunk_id] = reason
        return reason is None

    original_kept = [hit for hit in original if allowed(hit)]
    judgment_kept = [hit for hit in narrow_query_heads(subset, fused) if allowed(hit)]
    selected = select_laws(original_kept, judgment_kept, codes, category=category,
                           specific_first_ids=narrow_head_ids(subset))
    return preserve_exception(selected, subset.get("nutrition_function_exception", []), codes), rejected


def read_inputs(paths: list[Path], expected_rows: int) -> list[dict]:
    rows = []
    for path in paths:
        rows.extend(json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip())
    rows = [row for row in rows if row.get("reviewStatus") == "APPROVED"]
    ids = [row["id"] for row in rows]
    if len(rows) != expected_rows or len(ids) != len(set(ids)):
        raise ValueError(f"expected {expected_rows} distinct approved rows; found {len(rows)} rows, {len(set(ids))} IDs")
    return rows


def evaluate(selected: list, row: dict, codes) -> dict:
    ids = [hit.chunk_id for hit in selected]
    gold = [v[4:] for v in row.get("evidenceIds", []) if v.startswith("law:")]
    expected = row.get("violationCode") if row.get("decision") == "UNSUITABLE" else None
    returned_codes = {code for hit in selected for code in codes(hit)}
    return {"law_ids": ids, "code_supported": expected in returned_codes if expected else None,
            "gold_hits": sum(cid in ids for cid in gold), "gold_total": len(gold),
            "gold_missing": [cid for cid in gold if cid not in ids],
            "irrelevant_r012": ANNEX1_R012 in ids and expected != "3",
            "non_target_code_only_slots": (sum(bool(codes(hit)) and expected not in codes(hit)
                                                for hit in selected) if expected else None),
            "penalty_slots": sum(is_penalty_row(hit) for hit in selected)}


def stage_ranks(row: dict, original: list, subset: dict[str, list],
                fused: list, selected: list) -> dict:
    """Trace labeled rows after retrieval; labels never enter any query."""
    gold = [value[4:] for value in row.get("evidenceIds", []) if value.startswith("law:")]
    def rank(hits, cid):
        return next((i for i, hit in enumerate(hits, 1) if hit.chunk_id == cid), None)
    return {cid: {"original_full": rank(original, cid),
                  "subset_original": rank(subset["original"], cid),
                  "subset_queries": {name: rank(hits, cid) for name, hits in subset.items()
                                     if name != "original"},
                  "subset_fused": rank(fused, cid), "final": rank(selected, cid)}
            for cid in gold}


def summarize(records: list[dict], baseline: dict[str, dict]) -> dict:
    unsuitable = [r for r in records if r["code_supported"] is not None]
    success = {r["id"] for r in unsuitable if r["code_supported"]}
    old = {cid for cid, r in baseline.items() if r["code_supported"]}
    occupancy = Counter(cid.split(":", 1)[0] for r in records for cid in r["law_ids"])
    return {"rows": len(records), "code_supported": f"{len(success)}/{len(unsuitable)}",
            "gold_law_rows_in_top5": f"{sum(r['gold_hits'] for r in records)}/{sum(r['gold_total'] for r in records)}",
            "lost_baseline_successes": sorted(old - success), "newly_supported": sorted(success - old),
            "irrelevant_r012_cases": [r["id"] for r in records if r["irrelevant_r012"]],
            "non_target_code_only_slots": sum(r["non_target_code_only_slots"] or 0 for r in records),
            "law_slot_occupancy_by_document": occupancy.most_common(10),
            "penalty_slots": sum(r["penalty_slots"] for r in records),
            "token_overflow_cases": [r["id"] for r in records if r.get("token_overflow")],
            "token_unmeasured_cases": [r["id"] for r in records if r.get("token_overflow") is None]}


def count_chat_tokens(tokenizer, messages: list[dict]) -> int:
    if tokenizer.chat_template:
        encoded = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True)
        return len(encoded["input_ids"] if isinstance(encoded, Mapping) else encoded)
    return len(tokenizer.encode("\n".join(message["content"] for message in messages)))


def prompt_tokens(service, bundle, row: dict, selected: list, base_payload: dict, tokenizer) -> int:
    """Count the actual judge prompt after swapping only the law evidence."""
    from src.model.build_finetune_data import make_job
    from src.supervisor.fixed_review import model_messages
    from src.supervisor.retrieval_evidence import search_from_retrieval

    payload = dict(base_payload)
    payload["results"] = ([service._evidence(hit, "LEGAL_PROVISION", bundle).model_dump(mode="json")
                           for hit in selected] +
                          [item for item in base_payload["results"] if item["evidenceType"] != "LEGAL_PROVISION"])
    fixed = search_from_retrieval(payload, make_job(row))
    messages = model_messages(row["text"], row["productCategory"], fixed)
    return count_chat_tokens(tokenizer, messages)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index-version", required=True)
    ap.add_argument("--index-root", type=Path, default=None)
    ap.add_argument("--input", type=Path, action="append", required=True, help="Repeat for split files; APPROVED rows only")
    ap.add_argument("--expected-rows", type=int, default=79)
    ap.add_argument("--tokenizer", type=Path, help="Local judge tokenizer directory for prompt overflow check")
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--completion-reserve", type=int, default=512)
    ap.add_argument("--out", type=Path, default=Path("tmp/annex1_recall/experiment_79.json"))
    args = ap.parse_args(argv)
    rows = read_inputs(args.input, args.expected_rows)
    settings = {"retriever": "fused", "graph_expansion": False}
    if args.index_root is not None:
        settings["index_root"] = args.index_root
    service = initialize_search(args.index_version, **settings)
    bundle = service._bundle(args.index_version)
    if not bundle.judgment_ids:
        raise ValueError("index has no judgment rows")
    annex1 = load_annex1_codes()
    tokenizer = None
    if args.tokenizer:
        from transformers import AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True)
    codes = lambda hit: usable_codes_for_hit(hit, annex1)
    variants = {name: [] for name in ("baseline_v7_1", "scope_only", "rrf_weight_0_5",
               "replace_3", "preserve_2", "preserve_4", "narrow_heads",
               "narrow_heads_4", "exception_slot", "narrow_plus_exception",
               "narrow_heads_4_plus_exception", "guard_applicability",
               "guard_r012_signal", "guard_all", "penalty_demoted")}
    diagnostics = []
    for n, row in enumerate(rows, 1):
        query, category = row["text"], row["productCategory"]
        kw = {"scope": "law", "as_of_date": row["asOfDate"], "date_policy": "IN_FORCE", "filters": {}}
        subset_kw = kw | {"k": len(bundle.judgment_ids), "allowed_chunk_ids": bundle.judgment_ids}
        old_queries = legal_queries(query, category)
        proposed = hypothesis_queries(query, category)
        with bundle.encoder_lock:
            original = bundle.retriever.search(query, k=RERANK_DEPTH, **kw)
            subset = {"original": bundle.retriever.search(query, **subset_kw)}
            for item in proposed:
                subset[item.rule] = bundle.retriever.search(item.text, **subset_kw)
            examples, _ = example_ranking(bundle, query, subset["original"])
            if examples:
                subset["examples"] = examples
        old_names = {"original", "examples"} | {q.rule for q in old_queries}
        old_ranking = {name: hits for name, hits in subset.items() if name in old_names}
        rank_old = weighted_rrf(old_ranking) if len(old_ranking) > 1 else subset["original"]
        rank_new = weighted_rrf(subset) if len(subset) > 1 else subset["original"]
        rank_light = weighted_rrf(subset, derived_weight=.5) if len(subset) > 1 else subset["original"]
        choices = {
            "baseline_v7_1": select_laws(original, rank_old, codes, category=category),
            "scope_only": select_laws(original, rank_new, codes, category=category),
            "rrf_weight_0_5": select_laws(original, rank_light, codes, category=category),
            "replace_3": select_laws(original, rank_new, codes, category=category, preserve=False),
            "preserve_2": select_laws(original, rank_new, codes, category=category, slots=2),
            "preserve_4": select_laws(original, rank_new, codes, category=category, slots=4),
            "narrow_heads": select_laws(original, narrow_query_heads(subset, rank_new), codes, category=category),
            "narrow_heads_4": select_laws(original, narrow_query_heads(subset, rank_new),
                                           codes, category=category, slots=4),
            "penalty_demoted": select_laws(original, rank_new, codes, category=category, demote_penalties=True),
        }
        choices["exception_slot"] = preserve_exception(
            choices["scope_only"], subset.get("nutrition_function_exception", []), codes)
        choices["narrow_plus_exception"] = preserve_exception(
            choices["narrow_heads"], subset.get("nutrition_function_exception", []), codes)
        choices["narrow_heads_4_plus_exception"] = preserve_exception(
            choices["narrow_heads_4"], subset.get("nutrition_function_exception", []), codes)
        guard_rejections = {}
        for mode in ("applicability", "r012_signal", "all"):
            selected, rejected = guarded_selection(original, subset, rank_new, codes,
                ad_text=query, category=category, mode=mode)
            choices[f"guard_{mode}"] = selected
            guard_rejections[mode] = rejected
        base_payload = None
        if tokenizer:
            from src.model.build_finetune_data import make_job
            from src.supervisor.retrieval_evidence import retrieval_request
            from datetime import date
            response = service.search_evidence(retrieval_request(make_job(row), date.fromisoformat(row["asOfDate"])))
            if response.status in {"FAILED", "PARTIAL"}:
                raise RuntimeError(f"{row['id']}: evidence retrieval {response.status}")
            base_payload = response.model_dump(mode="json")
        for name, selected in choices.items():
            measured = evaluate(selected, row, codes)
            measured["prompt_tokens"] = (prompt_tokens(service, bundle, row, selected, base_payload, tokenizer)
                                         if tokenizer else None)
            measured["token_overflow"] = ((measured["prompt_tokens"] + args.completion_reserve) > args.max_tokens
                                          if tokenizer else None)
            variants[name].append({"id": row["id"], **measured})
        diagnostics.append({"id": row["id"], "old_rules": [q.rule for q in old_queries],
            "proposed_rules": [q.rule for q in proposed],
            "original_penalty_top5": sum(is_penalty_row(h) for h in original[:5]),
            "gold_stage_ranks": stage_ranks(row, original, subset, rank_new, choices["scope_only"]),
            "r012_stage_ranks": stage_ranks({"evidenceIds": ["law:" + ANNEX1_R012]},
                                          original, subset, rank_new, choices["narrow_plus_exception"])[ANNEX1_R012],
            "guard_rejections": guard_rejections})
        print(f"{n}/{len(rows)} {row['id']}", flush=True)
    baseline = {r["id"]: r for r in variants["baseline_v7_1"]}
    result = {"index_version": bundle.version, "index_metadata": bundle.retriever.meta,
        "input_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in args.input},
        "settings": {"graph_expansion": False, "law_top_k": 5, "judgment_slots": JUDGMENT_SLOTS,
                     "guard_version": GUARD_VERSION,
                     "tokenizer": str(args.tokenizer) if tokenizer else None,
                     "max_tokens": args.max_tokens, "completion_reserve": args.completion_reserve},
        "experiments": {name: {"summary": summarize(records, baseline), "records": records}
                        for name, records in variants.items()}, "diagnostics": diagnostics}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({name: value["summary"] for name, value in result["experiments"].items()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
