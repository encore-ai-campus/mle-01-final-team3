"""Run fixed-snapshot A/B/C/D judge comparisons and score every Validation row."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread

from scripts.cp08_metrics import aggregate_judge_metrics, case_groups
from src.model.runpod import eval_judge_vllm as engine


CONDITION_FILES = {"A": "eval-retrieved.jsonl", "B": "eval-cot.jsonl",
                   "C": "eval-react.jsonl", "D": "eval-cot-react.jsonl"}
CONDITION_NAMES = {"A": "Baseline", "B": "CoT", "C": "ReAct", "D": "CoT+ReAct"}


def parse_gpu_memory_mib(output: str) -> int | None:
    values = []
    for line in output.splitlines():
        value = line.strip()
        if value.isdigit():
            values.append(int(value))
    return max(values) if values else None


class GpuMemorySampler:
    """Sample nvidia-smi while a real evaluation runs; unavailable hosts report null."""

    def __init__(self, interval_seconds: float = 0.25):
        self.interval_seconds = interval_seconds
        self.peak_mib: int | None = None
        self._stop = Event()
        self._thread: Thread | None = None

    def sample_once(self) -> None:
        try:
            result = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                    capture_output=True, text=True, timeout=1, check=True)
        except (OSError, subprocess.SubprocessError):
            return
        current = parse_gpu_memory_mib(result.stdout)
        if current is not None:
            self.peak_mib = max(self.peak_mib or 0, current)

    def _poll(self) -> None:
        while not self._stop.is_set():
            self.sample_once()
            self._stop.wait(self.interval_seconds)

    def start(self) -> None:
        self.sample_once()
        self._thread = Thread(target=self._poll, name="cp08-gpu-memory-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)


class ConditionEvalError(ValueError):
    """A/B/C/D inputs or post-hoc labels are inconsistent."""


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: list[dict]) -> bytes:
    data = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
    path.write_bytes(data)
    return data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_state(path: Path, model: str) -> dict:
    from scripts.vllm_server import ServerError, status_server
    try:
        state = status_server(path)
    except (ServerError, OSError, ValueError, KeyError) as exc:
        raise ConditionEvalError(f"vLLM server state is not verifiably healthy: {exc}") from exc
    if state.get("alias") != model:
        raise ConditionEvalError(f"active vLLM alias {state.get('alias')!r} does not match requested {model!r}")
    return state


def _prompt_payload(row: dict) -> dict:
    try:
        return json.loads(row["prompt"][-1]["content"])
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise ConditionEvalError("malformed final user prompt in evaluation row") from exc


def _evidence_ids(row: dict) -> set[str]:
    return {evidence["id"] for evidence in _prompt_payload(row).get("evidence", []) if evidence.get("id")}


def _citable_evidence(row: dict) -> tuple[list[str], dict[str, list[str]]]:
    evidence = _prompt_payload(row).get("evidence", [])
    citable = [item for item in evidence if item.get("kind") == "LAW" and item.get("reference") and item.get("id")]
    return [item["id"] for item in citable], {item["id"]: item.get("allowedCodes", []) for item in citable}


def _case_metadata(dataset_dir: Path, labels_dir: Path, condition_rows: dict[str, list[dict]],
                   case_manifest: list[dict]) -> list[dict]:
    inputs = _read_jsonl(labels_dir / "validation_inputs.jsonl")
    targets = _read_jsonl(labels_dir / "validation_targets.jsonl")
    input_map = {row["id"]: row for row in inputs}
    target_map = {row["id"]: row for row in targets}
    manifest_map = {row["id"]: row for row in case_manifest}
    if len(input_map) != len(inputs) or input_map.keys() != target_map.keys() or input_map.keys() != manifest_map.keys():
        raise ConditionEvalError("Validation input/target/search sidecar IDs do not match uniquely")
    ordered_ids = [row["id"] for row in case_manifest]
    if any(len(condition_rows[key]) != len(ordered_ids) for key in CONDITION_FILES):
        raise ConditionEvalError("A/B/C/D row counts do not match the per-case manifest")
    result = []
    for index, row_id in enumerate(ordered_ids):
        target = target_map[row_id]
        gold_ids = set(target.get("evidenceIds") or [])
        payload = _prompt_payload(condition_rows["A"][index])
        context_value = payload.get("context")
        context = {}
        if isinstance(context_value, dict):
            context = context_value
        elif isinstance(context_value, str) and context_value.strip():
            try:
                decoded_context = json.loads(context_value)
                context = decoded_context if isinstance(decoded_context, dict) else {}
            except json.JSONDecodeError:
                context = {}
        original_facts = payload.get("productFacts") or context.get("productFacts") or []
        original_conditions = context.get("productConditions") or {}
        initial_ids = _evidence_ids(condition_rows["A"][index])
        final_ids = _evidence_ids(condition_rows["C"][index])
        gold_all = bool(gold_ids) and gold_ids <= initial_ids
        recovered = bool(gold_ids - initial_ids) and bool((gold_ids - initial_ids) & final_ids)
        meta = manifest_map[row_id]
        result.append({
            "id": row_id,
            "cp07Set": input_map[row_id].get("cp07Set", target.get("cp07Set")),
            "goldEvidenceIds": sorted(gold_ids),
            "originalProductFactsCount": len(original_facts) if isinstance(original_facts, list) else 0,
            "originalProductConditionsPresent": bool(original_conditions),
            "originalProductContextPresent": bool(context_value or payload.get("productFacts")),
            "goldAllInitial": gold_all if gold_ids else None,
            "goldAllAfterR3b": bool(gold_ids) and gold_ids <= final_ids if gold_ids else None,
            "supplementaryGoldRecovered": recovered,
            "r3bTriggered": bool(meta.get("R3bTriggered")),
            "initialSearchStatus": meta.get("initialSearchStatus"),
            "annexItemSearchStatus": meta.get("annexItemSearchStatus"),
            "newUniqueLegalResultCount": meta.get("newUniqueLegalResultCount", 0),
            "modelCallExpectedA": meta.get("modelCallExpectedA", True),
            "modelCallExpectedC": meta.get("modelCallExpectedC", True),
            "productionSkipReasonA": meta.get("productionSkipReasonA"),
            "productionSkipReasonC": meta.get("productionSkipReasonC"),
            "reactController": meta.get("reactController"),
            "replayedSearchCallsA": 1,
            "replayedSearchCallsC": 1 + int(meta.get("annexItemSearchCalls", 0)),
        })
    return result


def _failure_type(status: str | None, reason: str | None) -> str:
    upper_status, upper_reason = str(status or "").upper(), str(reason or "").upper()
    if upper_status == "FAILED" or "SEARCH_FAILED" in upper_reason or "SEARCH FAILURE" in upper_reason:
        return "SEARCH_FAILED"
    if upper_status in {"EMPTY", "NO_EVIDENCE"} or "NO_EVIDENCE" in upper_reason or "NO EVIDENCE" in upper_reason:
        return "NO_EVIDENCE"
    return "PRODUCTION_SKIP"


def _mock_send(body: dict) -> dict:
    """Label-blind valid v3 output used only to exercise the evaluation harness."""
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
        "sentenceId": "s1", "decision": "SUITABLE", "violationCode": None,
        "rationale": "Local mock response; not a model prediction.", "evidenceIds": [], "caseIds": []})}}]}


def run_conditions(dataset_dir: Path, labels_dir: Path, out_dir: Path, *, model: str, schema: dict, send,
                   conditions: tuple[str, ...] | list[str] = ("A", "B", "C", "D"), expected_rows: int = 64,
                   run_kind: str = "MODEL", input_cost_per_million: float | None = None,
                   output_cost_per_million: float | None = None,
                   gpu_memory_sampler: GpuMemorySampler | None = None, serving_state: dict | None = None,
                   frozen_model_manifest: Path | None = None,
                   live_search_calls: int = 0) -> dict:
    if out_dir.exists():
        raise ConditionEvalError(f"output path already exists: {out_dir}")
    if not conditions or any(condition not in CONDITION_FILES for condition in conditions):
        raise ConditionEvalError("unknown or empty A/B/C/D condition selection")
    condition_rows = {key: _read_jsonl(dataset_dir / filename) for key, filename in CONDITION_FILES.items()}
    case_manifest_path = dataset_dir / "per_case_experiment_manifest.jsonl"
    case_manifest = _read_jsonl(case_manifest_path)
    if len(case_manifest) != expected_rows or any(len(rows) != expected_rows for rows in condition_rows.values()):
        raise ConditionEvalError(f"expected {expected_rows} cases in each condition and sidecar")
    ids = [row.get("id") for row in case_manifest]
    if len(set(ids)) != len(ids) or any(not isinstance(value, str) for value in ids):
        raise ConditionEvalError("per-case manifest contains missing or duplicate IDs")
    metadata = _case_metadata(dataset_dir, labels_dir, condition_rows, case_manifest)
    if len(metadata) != expected_rows:
        raise ConditionEvalError("post-hoc metadata failed to align to every case")
    conditions_manifest_path = dataset_dir / "experiment_conditions.json"
    conditions_manifest_hash = _sha(conditions_manifest_path.read_bytes()) if conditions_manifest_path.is_file() else None
    schema_hash = _sha(json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    frozen_model = None
    if frozen_model_manifest:
        frozen_path = Path(frozen_model_manifest).resolve()
        frozen_model = {"path": str(frozen_path), "sha256": _sha(frozen_path.read_bytes()),
                        "modelAlias": model}
    out_dir.mkdir(parents=True, exist_ok=False)
    all_metrics = {}
    base_run = {
        "runKind": run_kind,
        "model": model,
        "generation": {"temperature": 0, "maxTokens": engine.MAX_NEW_TOKENS,
                       "responseSchemaSha256": schema_hash, "conditionsManifestSha256": conditions_manifest_hash},
        "liveSearchPerformed": live_search_calls > 0,
        "protectedTestAccessed": False,
        **({"servingState": serving_state} if serving_state else {}),
        **({"frozenModel": frozen_model} if frozen_model else {}),
        "evidenceMetricScope": {
            "originalProductFacts": "Input-side product evidence; excluded from legal citation scoring.",
            "legalEvidenceCitation": "Reviewed validation target law IDs matched against supplied citable law evidence.",
        },
    }
    for condition in conditions:
        rows = condition_rows[condition]
        call_rows, call_indices = [], []
        skip_predictions = {}
        for index, (row, meta) in enumerate(zip(rows, metadata)):
            call_field = "modelCallExpectedA" if condition in {"A", "B"} else "modelCallExpectedC"
            reason_field = "productionSkipReasonA" if condition in {"A", "B"} else "productionSkipReasonC"
            status = meta.get("annexItemSearchStatus") if condition in {"C", "D"} and meta.get("r3bTriggered") else meta.get("initialSearchStatus")
            if meta.get(call_field, True):
                call_rows.append(row)
                call_indices.append(index)
            else:
                reason = meta.get(reason_field)
                failure = _failure_type(status, reason)
                skip_predictions[index] = {
                    "example": index + 1, "sentenceId": _prompt_payload(row).get("sentenceId"),
                    "gold": json.loads(row["completion"][0]["content"]), "prediction": None,
                    "rejected": "no_evidence" if failure == "NO_EVIDENCE" else "search_failed" if failure == "SEARCH_FAILED" else "production_skip",
                    "raw": None, "seconds": 0.0, "inputTokens": 0, "outputTokens": 0, "modelCalls": 0,
                    "detected": False, "correctCode": False,
                    "goldEvidenceRetrieved": bool(_evidence_ids(row) & set(meta["goldEvidenceIds"])),
                    "goldEvidenceCited": False,
                    "citableEvidenceIds": _citable_evidence(row)[0],
                    "citableEvidenceCodes": _citable_evidence(row)[1],
                    "searchStatus": status, "failureType": failure,
                    "responseCategory": ("NO_EVIDENCE_NO_MODEL_CALL" if failure == "NO_EVIDENCE" else
                                         "SEARCH_FAILED_NO_MODEL_CALL" if failure == "SEARCH_FAILED" else
                                         "PRODUCTION_SKIP_NO_MODEL_CALL"),
                }
        called, _engine_metrics = engine.evaluate(call_rows, send, model, schema, []) if call_rows else ([], {})
        prediction_by_index = {index: prediction for index, prediction in zip(call_indices, called)}
        scored_rows, io_rows, execution_trace_rows = [], [], []
        for index, (row, meta) in enumerate(zip(rows, metadata)):
            prediction = skip_predictions.get(index) or prediction_by_index[index]
            condition_status = meta.get("annexItemSearchStatus") if condition in {"C", "D"} and meta.get("r3bTriggered") else meta.get("initialSearchStatus")
            prediction.update({"id": meta["id"], "condition": condition,
                               "searchStatus": condition_status,
                               "searchCalls": 0,
                               "replayedSearchCalls": meta["replayedSearchCallsC"] if condition in {"C", "D"} else meta["replayedSearchCallsA"],
                               "valid": prediction.get("prediction") is not None,
                               **{key: value for key, value in meta.items() if key in {
                                   "cp07Set", "goldEvidenceIds", "goldAllInitial", "goldAllAfterR3b",
                                   "supplementaryGoldRecovered", "r3bTriggered", "newUniqueLegalResultCount",
                                   "originalProductFactsCount", "originalProductConditionsPresent",
                                   "originalProductContextPresent"}}})
            if condition in {"C", "D"}:
                execution_trace_rows.append({"id": meta["id"], "condition": condition, "model": model,
                                             "reactController": meta.get("reactController"),
                                             "r3bTriggered": meta.get("r3bTriggered"),
                                             "searchStatus": condition_status})
            if gpu_memory_sampler:
                prediction["gpuMemoryPeakMiB"] = gpu_memory_sampler.peak_mib
            scored_rows.append(prediction)
            io_rows.append({
                "id": meta["id"], "condition": condition, "model": model,
                "requestSent": bool(prediction.get("modelCalls")),
                "prompt": row["prompt"],
                "generation": base_run["generation"],
                "searchStatus": condition_status,
                "failureType": prediction.get("failureType"),
                "responseCategory": prediction.get("responseCategory"),
                "response": prediction.get("raw"),
                "responseEnvelope": prediction.get("responseEnvelope"),
                "prediction": prediction.get("prediction"),
                "rejected": prediction.get("rejected"),
                "seconds": prediction.get("seconds"),
                "inputTokens": prediction.get("inputTokens"),
                "outputTokens": prediction.get("outputTokens"),
            })
        groups = case_groups(scored_rows)
        group_sizes = {name: len(indexes) for name, indexes in groups.items()}
        request_count = sum(row.get("modelCalls", 0) for row in scored_rows)
        valid_response_count = sum(bool(row.get("modelCalls")) and row.get("prediction") is not None
                                   for row in scored_rows)
        model_failure_count = sum(row.get("failureType") == "MODEL_FAILED" for row in scored_rows)
        invalid_response_count = request_count - valid_response_count
        condition_status = ("MOCK_HARNESS_ONLY" if run_kind == "MOCK_HARNESS_ONLY" else
                            "FAILED_ALL_MODEL_REQUESTS" if request_count and model_failure_count == request_count else
                            "FAILED_NO_VALID_RESPONSES" if request_count and valid_response_count == 0 else
                            "NO_MODEL_REQUESTS" if request_count == 0 else "EVALUATED")
        failure_summary = {
            "modelRequests": request_count,
            "validResponses": valid_response_count,
            "invalidResponses": invalid_response_count,
            "modelFailures": model_failure_count,
            "failureTypes": dict(sorted({key: sum(row.get("rejected") == key for row in scored_rows)
                                          for key in {row.get("rejected") for row in scored_rows if row.get("rejected")}}
                                         .items())),
        }
        if run_kind == "MOCK_HARNESS_ONLY":
            # Do not write gold-vs-prediction scores from a canned response as model performance.
            metrics_document = {**base_run, "condition": condition, "conditionName": CONDITION_NAMES[condition],
                                "notForModelComparison": True,
                                "evaluationStatus": condition_status,
                                "harness": {"rowsExercised": len(rows),
                                            "requestsSent": sum(bool(row.get("modelCalls")) for row in scored_rows),
                                            "schemaAcceptedResponses": sum(row.get("prediction") is not None for row in scored_rows),
                                            "invalidResponses": invalid_response_count,
                                            "noEvidenceRows": sum(row.get("failureType") == "NO_EVIDENCE" for row in scored_rows),
                                            "searchFailureRows": sum(row.get("failureType") == "SEARCH_FAILED" for row in scored_rows),
                                            "productionSkipRows": sum(row.get("failureType") == "PRODUCTION_SKIP" for row in scored_rows),
                                            "performanceMetricsWritten": False},
                                "groupSizes": group_sizes,
                                "replayedSearchCalls": sum(row["replayedSearchCalls"] for row in scored_rows),
                                "liveSearchCalls": live_search_calls}
        elif condition_status == "EVALUATED":
            metrics = aggregate_judge_metrics(scored_rows, input_cost_per_million=input_cost_per_million,
                                              output_cost_per_million=output_cost_per_million)
            group_metrics = {name: aggregate_judge_metrics([scored_rows[index] for index in indexes],
                                                           input_cost_per_million=input_cost_per_million,
                                                           output_cost_per_million=output_cost_per_million)
                             for name, indexes in groups.items()}
            metrics_document = {**base_run, "condition": condition, "conditionName": CONDITION_NAMES[condition],
                                "evaluationStatus": condition_status,
                                "notForModelComparison": False,
                                "metrics": metrics, "groupMetrics": group_metrics, "groupSizes": group_sizes,
                                "failureSummary": failure_summary,
                                "replayedSearchCalls": sum(row["replayedSearchCalls"] for row in scored_rows),
                                "liveSearchCalls": live_search_calls}
        else:
            metrics_document = {**base_run, "condition": condition, "conditionName": CONDITION_NAMES[condition],
                                "evaluationStatus": condition_status, "notForModelComparison": True,
                                "failureSummary": failure_summary, "groupSizes": group_sizes,
                                "replayedSearchCalls": sum(row["replayedSearchCalls"] for row in scored_rows),
                                "liveSearchCalls": live_search_calls}
        condition_dir = out_dir / condition
        condition_dir.mkdir()
        _write_jsonl(condition_dir / "model_io.jsonl", io_rows)
        if condition in {"C", "D"}:
            _write_jsonl(condition_dir / "execution_trace.jsonl", execution_trace_rows)
        if run_kind == "MOCK_HARNESS_ONLY":
            # Keep the harness evidence label-blind: no scored prediction or gold completion file is written.
            (condition_dir / "harness_checks.json").write_text(
                json.dumps(metrics_document["harness"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            _write_jsonl(condition_dir / "scored_predictions.jsonl", scored_rows)
        (condition_dir / "metrics.json").write_text(json.dumps(metrics_document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        all_metrics[condition] = metrics_document
    run_manifest = {**base_run, "conditions": list(conditions),
        "conditionMetrics": {key: value["metrics"] for key, value in all_metrics.items() if "metrics" in value},
        "harnessChecks": {key: value["harness"] for key, value in all_metrics.items() if "harness" in value},
        "conditionOutputs": {key: {"metrics": f"{key}/metrics.json", "modelIo": f"{key}/model_io.jsonl",
                                   **({"executionTrace": f"{key}/execution_trace.jsonl"} if key in {"C", "D"} else {}),
                                   **({"scoredPredictions": f"{key}/scored_predictions.jsonl"} if run_kind != "MOCK_HARNESS_ONLY"
                                      else {"harnessChecks": f"{key}/harness_checks.json"})} for key in conditions},
        "sameModelAndGenerationAcrossConditions": True,
        "conditionStatuses": {key: value["evaluationStatus"] for key, value in all_metrics.items()},
        "overallStatus": ("FAILED" if run_kind != "MOCK_HARNESS_ONLY" and any(
            value["evaluationStatus"] != "EVALUATED" for value in all_metrics.values()) else "COMPLETED")}
    (out_dir / "run_manifest.json").write_text(json.dumps(run_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return run_manifest


def _verify_base_reference(model: str, serving_state: dict, frozen_manifest: Path | None) -> dict:
    """Base-only reference run: no model selection, so the frozen fine-tuned manifest is not used.

    The fine-tuned selection policy is unchanged; this only proves the served weights are the preserved Base revision.
    """
    from scripts.cp08_model_freeze import BASE_REVISION
    if model != "qwen25-base":
        raise ConditionEvalError("--base-reference is only valid for the qwen25-base alias")
    if frozen_manifest:
        raise ConditionEvalError("--base-reference cannot be combined with --frozen-model-manifest")
    try:
        marker = Path("models/qwen25-7b.revision").read_text(encoding="ascii").strip()
    except OSError as exc:
        raise ConditionEvalError(f"cannot read Base revision marker: {exc}") from exc
    if marker != BASE_REVISION or serving_state.get("baseRevision") != BASE_REVISION:
        raise ConditionEvalError("served Base revision does not match the preserved revision marker")
    if serving_state.get("adapterPath") or serving_state.get("adapterHashes"):
        raise ConditionEvalError("--base-reference requires a server without any LoRA adapter")
    return {**serving_state, "baseReferenceRun": True, "modelSelection": "NONE (Base reference, not selectable)",
            "baseRevisionVerified": BASE_REVISION}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--labels-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--conditions", nargs="+", choices=tuple(CONDITION_FILES), default=list(CONDITION_FILES))
    parser.add_argument("--mock", action="store_true", help="exercise the harness with a label-blind canned response")
    parser.add_argument("--input-cost-per-million", type=float)
    parser.add_argument("--output-cost-per-million", type=float)
    parser.add_argument("--server-state", type=Path, default=Path("logs/vllm-active.json"))
    parser.add_argument("--frozen-model-manifest", type=Path)
    parser.add_argument("--base-reference", action="store_true",
                        help="run B/C/D on unmodified Qwen2.5-7B Base (no adapter, no model selection); "
                             "records the Base revision instead of a frozen fine-tuned manifest")
    args = parser.parse_args(argv)
    try:
        schema = json.loads(args.schema.read_text(encoding="utf-8"))
        api_key = engine.os.environ.get("VLLM_API_KEY", "")
        serving_state = None
        if not args.mock:
            engine.require_served_model(args.base_url, args.model, api_key=api_key)
            serving_state = _read_state(args.server_state, args.model)
            if args.base_reference:
                serving_state = _verify_base_reference(args.model, serving_state, args.frozen_model_manifest)
            elif set(args.conditions) != {"A"}:
                if not args.frozen_model_manifest:
                    raise ConditionEvalError("A/B/C/D comparison requires a frozen-model manifest")
                from scripts.cp08_model_freeze import FreezeError, verify_frozen_model
                try:
                    verified = verify_frozen_model(model=args.model, manifest=args.frozen_model_manifest,
                                                   server_state=serving_state,
                                                   base_revision_file=Path("models/qwen25-7b.revision"))
                except (FreezeError, OSError, ValueError, KeyError) as exc:
                    raise ConditionEvalError(f"selected frozen weights failed verification: {exc}") from exc
                serving_state = {**serving_state, "frozenManifestSha256": verified["manifestSha256"]}
        send = _mock_send if args.mock else engine.http_sender(args.base_url, api_key=api_key)
        sampler = None if args.mock else GpuMemorySampler()
        if sampler:
            sampler.start()
        try:
            report = run_conditions(args.dataset_dir, args.labels_dir, args.out_dir, model=args.model,
                                    schema=schema, send=send, conditions=args.conditions,
                                    run_kind="MOCK_HARNESS_ONLY" if args.mock else "MODEL",
                                    input_cost_per_million=args.input_cost_per_million,
                                    output_cost_per_million=args.output_cost_per_million,
                                    gpu_memory_sampler=sampler, serving_state=serving_state,
                                    frozen_model_manifest=args.frozen_model_manifest if serving_state and
                                    set(args.conditions) != {"A"} else None)
        finally:
            if sampler:
                sampler.stop()
    except (ConditionEvalError, OSError, ValueError, KeyError) as exc:
        print(f"CP08 condition evaluation stopped: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"runKind": report["runKind"], "model": report["model"], "conditions": report["conditions"],
                      "overallStatus": report["overallStatus"], "output": str(args.out_dir)}, ensure_ascii=False, indent=2))
    return 1 if report["overallStatus"] == "FAILED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
