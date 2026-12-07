"""Create and verify a write-once record for the CP08 selected fine-tuned checkpoint."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import sys


BASE_REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
MODEL_ALIASES = {"adguard-judge-v1", "adguard-judge-v2-hybrid", "adguard-judge-v2-retrieved"}
V1_ADAPTER = Path("/workspace/runpod-upload-v8_1_candidate_guard_graph/artifacts/adguard-judge-v1")


class FreezeError(ValueError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json(path: Path) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FreezeError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise FreezeError(f"expected a JSON object: {path}")
    return value


def _default_adapter(root: Path, model: str) -> Path:
    return V1_ADAPTER if model == "adguard-judge-v1" else root / "artifacts" / model


def _default_train_data(root: Path, model: str) -> Path:
    if model == "adguard-judge-v2-hybrid":
        return root / "train.jsonl"
    if model == "adguard-judge-v2-retrieved":
        return root / "comparisons/retrieved_train.jsonl"
    return Path("/workspace/adguard-judge/train.jsonl")


def _validate_adapter_base(adapter_dir: Path, revision: str) -> dict:
    config_path = adapter_dir / "adapter_config.json"
    weights_path = adapter_dir / "adapter_model.safetensors"
    if not config_path.is_file() or not weights_path.is_file():
        raise FreezeError(f"adapter config or weights are missing under {adapter_dir}")
    config = _json(config_path)
    recorded_base = config.get("base_model_name_or_path")
    if not isinstance(recorded_base, str) or revision not in recorded_base:
        raise FreezeError(f"adapter base model does not identify the frozen revision {revision}: {recorded_base!r}")
    return {"adapter_model.safetensors": _sha256(weights_path), "adapter_config.json": _sha256(config_path)}


def _validate_eval(eval_result: Path, model: str) -> tuple[dict, dict, Path, Path]:
    eval_result = Path(eval_result).resolve()
    run_path = eval_result / "run_manifest.json"
    metrics_path = eval_result / "A" / "metrics.json"
    run, metrics = _json(run_path), _json(metrics_path)
    sizes = metrics.get("groupSizes") or {}
    valid = (run.get("runKind") == "MODEL" and run.get("overallStatus") == "COMPLETED"
             and run.get("conditions") == ["A"] and run.get("conditionStatuses", {}).get("A") == "EVALUATED"
             and run.get("model") == model and metrics.get("evaluationStatus") == "EVALUATED"
             and metrics.get("notForModelComparison") is False
             and sizes.get("approved_validation") == 24 and sizes.get("ai_verified_validation") == 40
             and isinstance(metrics.get("groupMetrics", {}).get("approved_validation"), dict)
             and isinstance(metrics.get("groupMetrics", {}).get("ai_verified_validation"), dict))
    if not valid:
        raise FreezeError("candidate A evaluation is mock or incomplete, has the wrong alias, or lacks the 24/40 eligible groups")
    serving = run.get("servingState")
    if not isinstance(serving, dict) or serving.get("status") != "READY" or serving.get("alias") != model:
        raise FreezeError("candidate A evaluation has no matching READY serving-state provenance")
    return run, metrics, run_path, metrics_path


def _check_v1_eligibility(model: str, report_path: Path | None) -> dict | None:
    if model != "adguard-judge-v1":
        return None
    if report_path is None:
        raise FreezeError("LoRA v1 requires its zero-overlap Validation report")
    report = _json(report_path)
    if (report.get("validationRows") != 64 or report.get("overlapCount") != 0
            or report.get("eligibleForModelSelection") is not True):
        raise FreezeError("LoRA v1 Validation overlap audit is missing or reports overlap")
    return {"path": str(Path(report_path).resolve()), "sha256": _sha256(report_path),
            "validationRows": 64, "overlapCount": 0, "eligibleForModelSelection": True}


def freeze_model(*, model: str, eval_result: Path, reason: str, output: Path,
                 adapter_dir: Path | None = None, base_revision_file: Path | None = None,
                 train_data: Path | None = None, training_config: Path | None = None,
                 v1_overlap_report: Path | None = None, root: Path | None = None) -> dict:
    if model == "qwen25-base":
        raise FreezeError("Base is comparison-only and cannot be selected as the frozen A/B/C/D model")
    if model not in MODEL_ALIASES:
        raise FreezeError(f"model is not an eligible CP08 fine-tuned alias: {model}")
    if not isinstance(reason, str) or not reason.strip():
        raise FreezeError("a non-empty manual model selection reason is required")
    output = Path(output).resolve()
    if output.exists():
        raise FreezeError(f"selection manifest already exists and is write-once: {output}")
    package_root = Path(root).resolve() if root else Path.cwd().resolve()
    revision_path = Path(base_revision_file or package_root / "models/qwen25-7b.revision").resolve()
    try:
        revision = revision_path.read_text(encoding="ascii").strip()
    except OSError as exc:
        raise FreezeError(f"cannot read Base revision marker: {revision_path}") from exc
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or revision != BASE_REVISION:
        raise FreezeError(f"unexpected Base revision: {revision!r}")
    adapter_path = Path(adapter_dir or _default_adapter(package_root, model)).resolve()
    adapter_hashes = _validate_adapter_base(adapter_path, revision)
    run, metrics, run_path, metrics_path = _validate_eval(Path(eval_result), model)
    serving = run["servingState"]
    if (Path(serving.get("adapterPath") or "").resolve() != adapter_path
            or serving.get("baseRevision") != revision or serving.get("adapterHashes") != adapter_hashes):
        raise FreezeError("candidate A serving adapter/base revision does not match the current checkpoint hashes")
    v1_audit = _check_v1_eligibility(model, v1_overlap_report)
    data_path = Path(train_data or _default_train_data(package_root, model)).resolve()
    if not data_path.is_file():
        raise FreezeError(f"training data used by the candidate is missing; pass --train-data: {data_path}")
    data_hash = _sha256(data_path)
    runtime = {}
    training_provenance = {"kind": "legacy_not_captured", "details": "Original v1 training config was not captured in the CP08 package."}
    if training_config:
        training_path = Path(training_config).resolve()
        runtime = _json(training_path)
        recorded_data_hash = runtime.get("trainDataSha256")
        if recorded_data_hash and recorded_data_hash != data_hash:
            raise FreezeError("training runtime sidecar train-data hash does not match the supplied data")
        if model != "adguard-judge-v1" and not runtime.get("trainingSettings"):
            raise FreezeError("v2 training runtime sidecar is missing the actual training settings")
        training_provenance = {"kind": "captured_runtime_sidecar", "path": str(training_path),
                               "sha256": _sha256(training_path), "settings": runtime}
    elif model != "adguard-judge-v1":
        raise FreezeError("v2 selection requires --training-config captured from the actual training run")
    if runtime.get("trainDataSha256") and runtime["trainDataSha256"] != data_hash:
        raise FreezeError("training-data SHA-256 differs from the training runtime record")
    libraries = serving.get("runtime") or {}
    environment = {"python": libraries.get("python"), "platform": libraries.get("platform"),
                   "libraries": libraries.get("libraries", {})}
    record = {
        "formatVersion": 1, "createdAtUtc": datetime.now(timezone.utc).isoformat(),
        "modelAlias": model, "baseModel": "Qwen/Qwen2.5-7B-Instruct", "baseRevision": revision,
        "adapterPath": str(adapter_path), "adapterHashes": adapter_hashes,
        "trainingDataPath": str(data_path), "trainingDataSha256": data_hash,
        "trainingProvenance": training_provenance,
        "evaluation": {"runPath": str(run_path), "runManifestSha256": _sha256(run_path),
                        "metricsPath": str(metrics_path), "metricsSha256": _sha256(metrics_path),
                        "approvedRows": metrics["groupSizes"]["approved_validation"],
                        "aiVerifiedRows": metrics["groupSizes"]["ai_verified_validation"],
                        "approvedMetrics": metrics["groupMetrics"]["approved_validation"],
                        "aiVerifiedMetrics": metrics["groupMetrics"]["ai_verified_validation"]},
        "v1OverlapAudit": v1_audit,
        "selectionReason": reason.strip(),
        "inferenceSettings": {"generation": run.get("generation"),
                               "serving": serving.get("generationSettings")},
        "executionEnvironment": environment,
        "candidateAServingRunId": serving.get("runId"),
        "selectionPolicy": {"baseComparisonOnly": True, "primaryRows": 24,
                            "secondaryRows": 40, "manualSelection": True},
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except FileExistsError as exc:
        raise FreezeError(f"selection manifest already exists and is write-once: {output}") from exc
    return record


def verify_frozen_model(*, model: str, manifest: Path, server_state: dict | Path,
                        base_revision_file: Path | None = None) -> dict:
    manifest_path = Path(manifest).resolve()
    record = _json(manifest_path)
    if model != record.get("modelAlias"):
        raise FreezeError(f"served model alias {model!r} does not match frozen alias {record.get('modelAlias')!r}")
    if isinstance(server_state, (str, Path)):
        server = _json(Path(server_state))
    elif isinstance(server_state, dict):
        server = server_state
    else:
        raise FreezeError("server-state must be a JSON path or object")
    if server.get("status") != "READY" or server.get("alias") != model:
        raise FreezeError("active serving state is not READY for the frozen model alias")
    revision_path = Path(base_revision_file).resolve() if base_revision_file else None
    if revision_path:
        try:
            current_revision = revision_path.read_text(encoding="ascii").strip()
        except OSError as exc:
            raise FreezeError(f"cannot read Base revision marker: {revision_path}") from exc
        if current_revision != record.get("baseRevision"):
            raise FreezeError("Base revision marker does not match the frozen revision")
    if server.get("baseRevision") != record.get("baseRevision"):
        raise FreezeError("active server Base revision does not match the frozen revision")
    adapter_path = Path(record["adapterPath"])
    actual_hashes = _validate_adapter_base(adapter_path, record["baseRevision"])
    if actual_hashes != record.get("adapterHashes"):
        raise FreezeError("adapter hash mismatch against the write-once selection manifest")
    if (Path(server.get("adapterPath") or "").resolve() != adapter_path.resolve()
            or server.get("adapterHashes") != actual_hashes):
        raise FreezeError("active server loaded a different adapter path or adapter hash")
    return {"verified": True, "modelAlias": model, "manifestSha256": _sha256(manifest_path),
            "baseRevision": record["baseRevision"], "adapterHashes": actual_hashes,
            "serverRunId": server.get("runId")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--model", required=True)
    freeze.add_argument("--eval-result", type=Path, required=True)
    freeze.add_argument("--reason", required=True)
    freeze.add_argument("--output", type=Path, required=True)
    freeze.add_argument("--adapter-dir", type=Path)
    freeze.add_argument("--base-revision-file", type=Path)
    freeze.add_argument("--train-data", type=Path)
    freeze.add_argument("--training-config", type=Path)
    freeze.add_argument("--v1-overlap-report", type=Path)
    freeze.add_argument("--root", type=Path, default=Path.cwd())
    verify = sub.add_parser("verify")
    verify.add_argument("--model", required=True)
    verify.add_argument("--manifest", type=Path, required=True)
    verify.add_argument("--server-state", type=Path, required=True)
    verify.add_argument("--base-revision-file", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "freeze":
            record = freeze_model(model=args.model, eval_result=args.eval_result, reason=args.reason,
                                  output=args.output, adapter_dir=args.adapter_dir,
                                  base_revision_file=args.base_revision_file, train_data=args.train_data,
                                  training_config=args.training_config, v1_overlap_report=args.v1_overlap_report,
                                  root=args.root)
            result = {"modelAlias": record["modelAlias"], "manifest": str(args.output),
                      "baseRevision": record["baseRevision"], "adapterHashes": record["adapterHashes"]}
        else:
            result = verify_frozen_model(model=args.model, manifest=args.manifest,
                                         server_state=args.server_state,
                                         base_revision_file=args.base_revision_file)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (FreezeError, OSError, ValueError, KeyError) as exc:
        print(f"CP08 model freeze/verify failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
