"""진단: 64건 전체에 법령 보완 검색을 1회씩 돌려, 깊이 확장만으로 놓친 근거가 들어오는지 본다.

C/D 실험 결과가 아니다. 근거 부족 규칙을 고르기 전에 '보완 검색 수단 자체가 효과가 있는지'를 확인하는 용도다.
모든 표본에 무조건 보완 검색을 하므로, 규칙별 효과는 이 파일에서 규칙이 발동한 행만 골라 읽으면 된다.

  uv run python -m scripts.probe_cp07_supplementary_search \
      --run-dir data/data_evaluation/cot_react/judge_cp07_val64 --legal-top-k 10 20

출력: <run-dir>/diagnostics/retry_probe_legal_k<K>.jsonl (보완 요청·응답 원문, snapshot_record 형식), probe_manifest.json
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from scripts.capture_initial_search import capture, search_config, start_service
import time

from scripts.cp07_evidence_gap_rules import fixed_results, gap_rules
from src.retrieval.bm25_retriever import ROOT, file_sha256
from src.retrieval.search_snapshot import (
    annex_item_search, read_jsonl, snapshot_record, supplementary_request, write_jsonl,
)


def retry_context(mode: str, initial_record: dict, job_row: dict) -> str | None:
    """보완 질의 문맥. 최초 검색 응답 필드에서만 만든다 (정답 미사용)."""
    if mode == "none":
        return None
    fixed = fixed_results(initial_record["response"], job_row)
    if mode == "top_judgment_quote":
        judg = [f for f in fixed if f["evidence_type"] == "LEGAL_PROVISION" and f["allowed_codes"]]
        return " ".join(judg[0]["quote"].split()) if judg else None
    if mode == "referenced_provisions":
        refs = gap_rules(fixed)["R3a"]["referenced"]
        return " ".join(refs) if refs else None
    raise ValueError(mode)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--legal-top-k", type=int, nargs="+", default=[10])
    p.add_argument("--context-mode", choices=("none", "top_judgment_quote", "referenced_provisions"), default="none")
    p.add_argument("--annex-items", action="store_true",
                   help="깊이·문맥 대신 구조 조회: R3b가 찾은 호 머리행의 목 행을 붙인다 (R3b 발동 표본만)")
    p.add_argument("--env-file", type=Path, default=ROOT / ".env")
    a = p.parse_args(argv)

    snap_path = a.run_dir / "initial_search" / "initial_search.jsonl"
    initial = read_jsonl(snap_path)
    with (a.run_dir / "inputs" / "judge_search_input.jsonl").open(encoding="utf-8") as fh:
        rows = {r["id"]: r for r in map(json.loads, fh)}
    out_dir = a.run_dir / "diagnostics"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((a.run_dir / "initial_search" / "manifest.json").read_text(encoding="utf-8"))
    index_version = manifest["search"]["resolvedIndexVersion"]
    service, trace, init_seconds = start_service(index_version, manifest["search"]["legalStrategy"], True, a.env_file)
    outputs = {}
    if a.annex_items:
        records = []
        for rec in initial:
            heads = gap_rules(fixed_results(rec["response"], rows[rec["sampleId"]]))["R3b"]["headChunkIds"]
            if not heads:
                continue
            started = time.perf_counter()
            request, response, _ = annex_item_search(service.annex_items, rec["request"], rec["response"], heads)
            records.append(snapshot_record(rec["sampleId"], request, response, record_type="retry_search_probe",
                                           extra={"split": rec.get("split"), "mode": "annex_items",
                                                  "headChunkIds": heads,
                                                  "elapsedMs": round((time.perf_counter() - started) * 1000, 1)}))
        out = out_dir / "retry_probe_annex_items.jsonl"
        if out.exists():
            raise SystemExit(f"{out}가 이미 있습니다 (덮어쓰지 않음)")
        write_jsonl(out, records)
        outputs[out.name] = file_sha256(out)
        print(out, len(records), flush=True)
    for k in ([] if a.annex_items else a.legal_top_k):
        records = []
        for rec in initial:
            context = retry_context(a.context_mode, rec, rows[rec["sampleId"]])
            if a.context_mode != "none" and context is None:
                continue  # 문맥을 만들 수 없는 표본은 이 변형에서 보완 검색하지 않는다
            request = supplementary_request(rec["request"], rec["response"], ["LEGAL_PROVISION"],
                                            top_k={"LEGAL_PROVISION": k}, context=context)
            records.append(capture(service, trace, rec["sampleId"], request, smoke=False, repeat_check=False,
                                   record_type="retry_search_probe", extra={"split": rec.get("split"),
                                                                            "contextMode": a.context_mode}))
        suffix = "" if a.context_mode == "none" else f"_ctx-{a.context_mode}"
        out = out_dir / f"retry_probe_legal_k{k}{suffix}.jsonl"
        if out.exists():
            raise SystemExit(f"{out}가 이미 있습니다 (덮어쓰지 않음)")
        write_jsonl(out, records)
        outputs[out.name] = file_sha256(out)
        print(out, len(records), flush=True)
    variant = "_annex_items" if a.annex_items else ("" if a.context_mode == "none" else "_ctx-" + a.context_mode)
    manifest_path = out_dir / f"probe_manifest{variant}.json"
    manifest_path.write_text(json.dumps({
        "artifact": "cp07_val64_supplementary_search_probe",
        "notice": "진단용. 모든 표본에 법령 보완 검색 1회(규칙 무관). C/D 실험 결과 아님.",
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "initialSearch": {"path": str(snap_path), "sha256": file_sha256(snap_path)},
        "search": search_config(service, legal_strategy=manifest["search"]["legalStrategy"],
                                requested_index=index_version, init_seconds=init_seconds),
        "retry": ({"targets": ["LEGAL_PROVISION"], "mode": "annex_items (R3b 머리행의 목 행 구조 조회)"}
                  if a.annex_items else
                  {"targets": ["LEGAL_PROVISION"], "legalTopK": a.legal_top_k, "contextMode": a.context_mode}),
        "output": outputs,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
