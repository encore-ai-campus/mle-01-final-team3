"""Export a small, reviewable record from a local Agent integration run.

Only allowlisted fields and log events are copied. Raw inputs remain outside Git.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


LOG_EVENTS = (
    ("index_ready", "evidence index ready"),
    ("search_requested", "evidence search request"),
    ("graph_expansion", "graph expansion"),
    ("search_completed", "evidence search completed"),
    ("model_response", "/v1/chat/completions"),
    ("backend_completion", "/internal/v1/review-runs/"),
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def log_events(path: Path) -> list[dict[str, str | int | None]]:
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ ", line)
        if not match:
            continue
        for name, marker in LOG_EVENTS:
            if marker not in line:
                continue
            status_match = re.search(r'HTTP/1\.1 (\d{3}) ', line)
            events.append(
                {
                    "event": name,
                    "loggedAt": match.group(1),
                    "httpStatus": int(status_match.group(1)) if status_match else None,
                }
            )
            break
    return events


def export(integration_path: Path, worker_path: Path, report_path: Path) -> dict:
    integration = json.loads(integration_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    steps = {step["step"]: step for step in integration["steps"]}
    before = steps["run_status_before_worker"]["body"]
    after = steps["run_status_final"]["body"]
    saved = report["report"]
    if not (before["runId"] == after["runId"] == report["latestRunId"] == saved["runId"]):
        raise ValueError("Run IDs in the three inputs do not match")
    if not (before["reviewId"] == after["reviewId"] == report["reviewId"]):
        raise ValueError("Review IDs in the inputs do not match")

    events = log_events(worker_path)
    return {
        "schemaVersion": 1,
        "sourceFiles": [
            {"name": path.name, "sha256": sha256(path)}
            for path in (integration_path, worker_path, report_path)
        ],
        "run": {
            "reviewId": report["reviewId"],
            "runId": saved["runId"],
            "productCategory": report["productCategory"],
            "stage": saved["stage"],
            "startedAt": before["startedAt"],
            "finishedAt": after["finishedAt"],
            "statusBeforeWorker": before["runStatus"],
            "statusAfterWorker": after["runStatus"],
            "workerExitCode": steps["worker_exit"]["code"],
            "workerSeconds": steps["worker_exit"]["seconds"],
        },
        "observedEvents": events,
        "verification": {
            "loginHttpStatus": steps["login"]["status"],
            "runBeforeHttpStatus": steps["run_status_before_worker"]["status"],
            "runAfterHttpStatus": steps["run_status_final"]["status"],
            "reportFetchHttpStatus": steps["report"]["status"],
            "reportVersion": saved["version"],
            "reportDecision": saved["decision"],
            "findingCount": len(saved["findings"]),
            "citationChunkIds": [
                source["chunkId"]
                for finding in saved["findings"]
                for source in finding["sources"]
            ],
            "legalSubmissionPresent": report["legal"] is not None,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--integration", type=Path, required=True)
    parser.add_argument("--worker-log", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = export(args.integration, args.worker_log, args.report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
