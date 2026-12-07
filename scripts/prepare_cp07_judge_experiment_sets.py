"""Build fixed-snapshot CP07 Validation prompts for Baseline, CoT, ReAct, and CoT+ReAct.

Labels are loaded only to form completion targets. Search inputs and prompts are built
from the separate input file, the frozen initial-search snapshot, and the recorded R3b
annex-item replay. No live search is performed.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path
import sys

from scripts.cp07_evidence_gap_rules import fixed_results, gap_rules
from src.model.build_finetune_data import build_example, make_job, production_skip_reason
from src.retrieval.search_snapshot import ReplaySearch, annex_item_search, read_jsonl
from src.supervisor.retrieval_evidence import retrieval_request, search_from_retrieval

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "tmp" / "cp07_lora_v2" / "source_20261206_v2"
DEFAULT_SNAPSHOT_DIR = ROOT / "data" / "data_evaluation" / "cot_react" / "judge_cp07_val64"
DEFAULT_TRAIN_JSONL = ROOT / "tmp" / "cp07_lora_v2" / "runpod_upload_20261206" / "train.jsonl"
DEFAULT_TRAIN_MANIFEST = DEFAULT_TRAIN_JSONL.with_suffix(".manifest.json")
DEFAULT_OUT_DIR = ROOT / "tmp" / "cp07_lora_v2" / "data_release_20261206"
CONDITIONS = {"A": "baseline", "B": "cot", "C": "react", "D": "cot_react"}
CONDITION_FILES = {"A": "eval-retrieved.jsonl", "B": "eval-cot.jsonl",
                   "C": "eval-react.jsonl", "D": "eval-cot-react.jsonl"}
COT_INSTRUCTION = (
    "다음 순서로 근거를 검토한 뒤 최종 JSON만 출력하세요. "
    "(1) 광고 문구의 주장을 확인하고, (2) 각 법령 인용의 적용 조건·기준일·allowedCodes를 대조하며, "
    "(3) 예외나 반대 근거를 확인하고, (4) 가장 적절한 대표 코드와 근거를 선택하세요. "
    "중간 추론은 JSON 밖에 쓰지 말고 rationale에는 결론에 필요한 근거 요지만 간결하게 적으세요."
)


class ExperimentDataError(ValueError):
    """The frozen input, snapshot replay, or condition outputs are inconsistent."""


def snapshot_paths(snapshot_dir: Path) -> tuple[Path, Path]:
    """Resolve either the original nested source layout or CP08's frozen flat copy."""
    nested_initial = snapshot_dir / "initial_search" / "initial_search.jsonl"
    nested_retry = snapshot_dir / "diagnostics" / "retry_probe_annex_items.jsonl"
    flat_initial = snapshot_dir / "initial_search.jsonl"
    flat_retry = snapshot_dir / "r3b_annex_items_probe.jsonl"
    if nested_initial.is_file() and nested_retry.is_file():
        return nested_initial, nested_retry
    if flat_initial.is_file() and flat_retry.is_file():
        return flat_initial, flat_retry
    raise ExperimentDataError(f"frozen initial/R3b snapshot files missing under {snapshot_dir}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_sha256(value) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(data)


def pair_validation_rows(inputs: list[dict], targets: list[dict]) -> list[tuple[dict, dict]]:
    def unique(rows: list[dict], kind: str) -> dict[str, dict]:
        result = {}
        for row in rows:
            row_id = row.get("id")
            if not isinstance(row_id, str) or not row_id or row_id in result:
                raise ExperimentDataError(f"{kind}: ID 누락 또는 중복")
            result[row_id] = row
        return result

    input_map, target_map = unique(inputs, "validation inputs"), unique(targets, "validation targets")
    if input_map.keys() != target_map.keys():
        raise ExperimentDataError("Validation 입력·정답 ID 집합 불일치")
    forbidden = {"decision", "violationCode", "additionalViolationCodes", "evidenceIds", "rationale", "reference"}
    if any(forbidden & set(row) for row in inputs):
        raise ExperimentDataError("Validation input 파일에 정답 필드가 섞여 있음")
    return [(input_map[row_id], target_map[row_id]) for row_id in input_map]


def react_controller_trace(triggered: bool, head_chunk_ids: list[str], new_unique_count: int,
                           retry_status: str | None) -> str:
    """Describe only the deterministic R3b controller action; never include target labels."""
    if not triggered:
        return ("[ReAct 검색 제어 기록] 최초 검색 결과에 R3b 호 머리행/목 행 공백이 없어 "
                "보완 검색을 호출하지 않았습니다. 아래 evidence는 최초 검색 결과입니다.")
    heads = ", ".join(head_chunk_ids)
    if retry_status == "FAILED":
        observation = "보완 검색이 FAILED로 끝나 새 근거를 추가하지 않았습니다."
    else:
        observation = f"보완 결과 중 중복을 제거하고 새 법령 근거 {new_unique_count}개를 최초 결과 뒤에 병합했습니다."
    return ("[ReAct 검색 제어 기록] 최초 검색에서 R3b 호 머리행은 있으나 해당 호의 목 행이 없음을 관찰했습니다. "
            f"Action: annex_item_search(headChunkIds=[{heads}])를 1회 호출했습니다. "
            f"Observation: {observation} 아래 요청의 evidence에는 병합 결과를 사용합니다.")


def condition_messages(base_messages: list[dict], condition: str, react_trace: str | None = None) -> list[dict]:
    """Build classifier prompts; ReAct controller state is recorded outside the prompt."""
    if condition not in CONDITIONS:
        raise ValueError(f"unknown condition: {condition}")
    messages = deepcopy(base_messages)
    if condition in {"B", "D"}:
        messages[0]["content"] += "\n\n[단계별 근거 검토 지시]\n" + COT_INSTRUCTION
    return messages


def _count_target_evidence(target: dict) -> bool:
    return bool(target.get("evidenceIds"))


def _write_jsonl(path: Path, rows: list[dict]) -> bytes:
    data = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
    path.write_bytes(data)
    return data


def prepare(data_dir: Path, snapshot_dir: Path, train_jsonl: Path, train_manifest: Path, out_dir: Path) -> dict:
    if out_dir.exists():
        raise ExperimentDataError(f"출력 경로가 이미 있습니다 (덮어쓰지 않음): {out_dir}")
    inputs = [json.loads(line) for line in (data_dir / "validation_inputs.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    targets = [json.loads(line) for line in (data_dir / "validation_targets.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    input_path, target_path = data_dir / "validation_inputs.jsonl", data_dir / "validation_targets.jsonl"
    source_audit_path = data_dir / "audit.json"
    source_audit = json.loads(source_audit_path.read_text(encoding="utf-8"))
    pairs = pair_validation_rows(inputs, targets)
    if len(pairs) != 64 or any(source.get("split") != "validation" for source, _ in pairs):
        raise ExperimentDataError("Validation 입력은 64건이어야 하며 다른 split을 포함할 수 없습니다")

    initial_path, retry_path = snapshot_paths(snapshot_dir)
    initial_records = read_jsonl(initial_path, "initial_search")
    retry_records = read_jsonl(retry_path, "retry_search_probe")
    input_ids = {source["id"] for source, _ in pairs}
    if len(initial_records) != 64 or {row["sampleId"] for row in initial_records} != input_ids:
        raise ExperimentDataError("고정 최초 검색 스냅샷이 Validation 64건과 일치하지 않습니다")

    initial_replay, retry_replay = ReplaySearch(initial_records), ReplaySearch(retry_records)
    retry_by_id = {record["sampleId"]: record for record in retry_records}
    output_rows = {condition: [] for condition in CONDITIONS}
    case_manifest = []
    response_status_counts, retry_status_counts, model_skip_counts = Counter(), Counter(), Counter()
    r3b_ids, r3b_remaining_ids = set(), set()

    for source, target in pairs:
        row = {**source, **target}
        job = make_job(row)
        request = retrieval_request(job, date.fromisoformat(row["asOfDate"]))
        initial_response = initial_replay(request)
        response_status_counts[initial_response["status"]] += 1
        initial_search = search_from_retrieval(initial_response, job)
        initial_fixed = fixed_results(initial_response, row)
        r3b = gap_rules(initial_fixed)["R3b"]
        triggered = bool(r3b["fire"])
        initial_ids = {(item["evidenceType"], item["chunkId"]) for item in initial_response.get("results", [])}
        final_response = initial_response
        retry_response = None
        new_count = 0
        head_ids = list(r3b["headChunkIds"])
        if triggered:
            r3b_ids.add(row["id"])
            recorded = retry_by_id.get(row["id"])
            if recorded is None or recorded.get("headChunkIds") != head_ids:
                raise ExperimentDataError(f"{row['id']}: R3b 진단의 머리행이 규칙 재현 결과와 다릅니다")
            retry_request, retry_response, final_response = annex_item_search(
                lambda query, _heads: retry_replay(query), request, initial_response, head_ids)
            if retry_request.get("requestId") != recorded["request"].get("requestId"):
                raise ExperimentDataError(f"{row['id']}: R3b 보완 요청 ID가 진단 스냅샷과 다릅니다")
            retry_status_counts[retry_response["status"]] += 1
            final_ids = {(item["evidenceType"], item["chunkId"]) for item in final_response.get("results", [])}
            new_count = len(final_ids - initial_ids)

        react_trace = react_controller_trace(triggered, head_ids, new_count,
                                             retry_response.get("status") if retry_response else None)
        final_r3b = gap_rules(fixed_results(final_response, row))["R3b"]
        if final_r3b["fire"]:
            r3b_remaining_ids.add(row["id"])
        react_search = search_from_retrieval(final_response, job) if triggered else initial_search
        skip_initial = production_skip_reason(row, initial_search)
        skip_react = production_skip_reason(row, react_search)
        model_skip_counts[f"A:{skip_initial or 'CALL'}"] += 1
        model_skip_counts[f"C:{skip_react or 'CALL'}"] += 1
        target_example = build_example(row, initial_search, strict=False)
        completion = target_example["completion"]
        for condition, search in (("A", initial_search), ("B", initial_search),
                                  ("C", react_search), ("D", react_search)):
            base = build_example(row, search, strict=False)
            prompt = condition_messages(base["prompt"], condition)
            output_rows[condition].append({"prompt": prompt, "completion": completion})

        case_manifest.append({
            "id": row["id"],
            "initialSearchStatus": initial_response["status"],
            "initialResultCount": len(initial_response.get("results", [])),
            "initialLegalResultCount": sum(item.get("evidenceType") == "LEGAL_PROVISION" for item in initial_response.get("results", [])),
            "modelCallExpectedA": skip_initial is None,
            "productionSkipReasonA": skip_initial,
            "R3bTriggered": triggered,
            "reactController": {
                "action": "annex_item_search" if triggered else "none",
                "headChunkIds": head_ids,
                "calls": 1 if triggered else 0,
                "status": retry_response.get("status") if retry_response else None,
                "newUniqueLegalResultCount": new_count,
                "trace": react_trace,
            },
            "headChunkIds": head_ids,
            "annexItemSearchCalls": 1 if triggered else 0,
            "annexItemSearchStatus": retry_response.get("status") if retry_response else None,
            "newUniqueLegalResultCount": new_count,
            "mergedResultCount": len(final_response.get("results", [])),
            "R3bStillTriggeredAfterSupplement": bool(final_r3b["fire"]),
            "remainingHeadChunkIdsAfterSupplement": list(final_r3b["headChunkIds"]),
            "finalSearchStatus": final_response.get("status"),
            "finalEvidenceCount": len(final_response.get("results", [])),
            "modelCallExpectedC": skip_react is None,
            "productionSkipReasonC": skip_react,
        })

    if r3b_ids != {record["sampleId"] for record in retry_records}:
        raise ExperimentDataError("R3b 발동 행과 보완 검색 진단 스냅샷 행이 일치하지 않습니다")
    if initial_replay.misses or retry_replay.misses or initial_replay.calls != 64 or retry_replay.calls != len(r3b_ids):
        raise ExperimentDataError(
            f"ReplaySearch 검증 실패: initial misses={len(initial_replay.misses)}, "
            f"retry misses={len(retry_replay.misses)}, calls={initial_replay.calls}/{retry_replay.calls}"
        )
    if any(len(rows) != 64 for rows in output_rows.values()):
        raise ExperimentDataError("실험 조건 간 Validation 표본이 누락되었습니다")
    if not train_jsonl.is_file() or not train_manifest.is_file():
        raise ExperimentDataError("검증된 Train JSONL 또는 빌드 manifest가 없습니다")
    train_rows = [json.loads(line) for line in train_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    train_build = json.loads(train_manifest.read_text(encoding="utf-8"))
    if len(train_rows) != train_build.get("examples"):
        raise ExperimentDataError("Train JSONL 행 수와 기존 빌드 manifest가 다릅니다")

    out_dir.mkdir(parents=True, exist_ok=False)
    train_bytes = train_jsonl.read_bytes()
    (out_dir / "train.jsonl").write_bytes(train_bytes)
    train_manifest_bytes = train_manifest.read_bytes()
    (out_dir / "train.manifest.json").write_bytes(train_manifest_bytes)
    outputs = {
        "train.jsonl": {"sha256": sha256_bytes(train_bytes), "rows": len(train_rows)},
        "train.manifest.json": {"sha256": sha256_bytes(train_manifest_bytes)},
    }
    for condition, filename in CONDITION_FILES.items():
        data = _write_jsonl(out_dir / filename, output_rows[condition])
        outputs[filename] = {"sha256": sha256_bytes(data), "rows": len(output_rows[condition])}
    # The training loop uses the same frozen A prompt for validation loss.
    validation_bytes = (out_dir / CONDITION_FILES["A"]).read_bytes()
    (out_dir / "validation.jsonl").write_bytes(validation_bytes)
    outputs["validation.jsonl"] = {"sha256": sha256_bytes(validation_bytes), "rows": 64,
                                   "sameAs": CONDITION_FILES["A"]}
    case_bytes = _write_jsonl(out_dir / "per_case_experiment_manifest.jsonl", case_manifest)
    outputs["per_case_experiment_manifest.jsonl"] = {"sha256": sha256_bytes(case_bytes), "rows": 64}

    target_evidence_rows = sum(_count_target_evidence(target) for _, target in pairs)
    manifest = {
        "artifact": "cp07_lora_v2_cot_react_validation_inputs",
        "source": {
            "validationInputsPath": str(input_path), "validationInputsSha256": sha256_bytes(input_path.read_bytes()),
            "validationTargetsPath": str(target_path), "validationTargetsSha256": sha256_bytes(target_path.read_bytes()),
            "sourceAuditPath": str(source_audit_path),
            "sourceArchive": source_audit.get("sourceArchive"),
        },
        "dataset": {"inputRows": len(inputs), "targetRows": len(targets),
                    "targetRowsWithEvidenceIds": target_evidence_rows,
                    "targetRowsWithoutEvidenceIds": len(targets) - target_evidence_rows},
        "targetBoundary": "Validation labels were used only to form completion targets; they are absent from all prompt messages.",
        "snapshot": {
            "initialPath": str(initial_path), "initialSha256": sha256_bytes(initial_path.read_bytes()),
            "initialIndexVersion": next(iter({row["response"].get("indexVersion") for row in initial_records})),
            "initialReplayCalls": initial_replay.calls, "initialReplayMisses": len(initial_replay.misses),
            "initialStatusCounts": dict(response_status_counts),
            "r3bRule": "head row present and child item row missing; initial response only",
            "r3bTriggeredRows": len(r3b_ids), "annexItemReplayCalls": retry_replay.calls,
            "annexItemReplayMisses": len(retry_replay.misses),
            "r3bStillTriggeredAfterSupplementRows": len(r3b_remaining_ids),
            "r3bRemainingAfterSupplementIds": sorted(r3b_remaining_ids),
            "annexDiagnosticPath": str(retry_path), "annexDiagnosticSha256": sha256_bytes(retry_path.read_bytes()),
            "retryStatusCounts": dict(retry_status_counts),
        },
        "conditions": {
            "A": {"name": "Baseline", "prompt": "existing fixed_review.model_messages", "search": "initial snapshot"},
            "B": {"name": "CoT", "prompt": "A + ordered evidence-check instruction", "search": "initial snapshot"},
            "C": {"name": "ReAct", "prompt": "same classifier prompt as A", "search": "initial snapshot; annex_item_search once only when R3b fires; controller trace logged separately"},
            "D": {"name": "CoT+ReAct", "prompt": "same classifier prompt as B", "search": "same as C; controller trace logged separately"},
        },
        "generation": {"temperature": 0, "doSample": False, "maxNewTokens": 512,
                       "responseSchema": "existing Judge prediction schema; same for A/B/C/D"},
        "productionModelCallStatusCounts": dict(model_skip_counts),
        "all64RetainedPerCondition": True,
        "liveSearchPerformed": False,
        "trainBuild": {"path": str(train_jsonl), "sha256": sha256_bytes(train_bytes),
                       "examples": len(train_rows), "tokensChecked": train_build.get("tokens") is not None},
        "outputs": outputs,
    }
    (out_dir / "experiment_conditions.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output_hashes = {name: meta["sha256"] for name, meta in outputs.items()}
    output_hashes["experiment_conditions.json"] = sha256_bytes((out_dir / "experiment_conditions.json").read_bytes())
    (out_dir / "SHA256SUMS.txt").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in sorted(output_hashes.items())), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--snapshot-dir", type=Path, default=DEFAULT_SNAPSHOT_DIR)
    parser.add_argument("--train-jsonl", type=Path, default=DEFAULT_TRAIN_JSONL)
    parser.add_argument("--train-manifest", type=Path, default=DEFAULT_TRAIN_MANIFEST)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args(argv)
    try:
        report = prepare(args.data_dir, args.snapshot_dir, args.train_jsonl, args.train_manifest, args.out_dir)
    except (ExperimentDataError, OSError, ValueError, KeyError) as exc:
        print(f"CP07 실험 데이터 준비 중단: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"trainRows": report["trainBuild"]["examples"],
                      "validationRowsPerCondition": 64,
                      "conditions": list(CONDITIONS.values()),
                      "r3bTriggeredRows": report["snapshot"]["r3bTriggeredRows"],
                      "output": str(args.out_dir)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
