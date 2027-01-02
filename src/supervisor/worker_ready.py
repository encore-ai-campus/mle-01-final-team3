"""Worker가 작업을 받을 준비가 됐는지 남기고 확인한다 (CP35-3).

프로세스가 떠 있는 것과 작업을 정상 처리할 수 있는 것은 다르다. 심의 프로세스(review_worker --serve)가 준비를 마친 뒤
상태 파일을 쓰고, Docker healthcheck가 `python -m src.supervisor.worker_ready`로 읽는다. 준비되지 않아도 작업 처리
방식은 바꾸지 않는다. 분류기를 쓰지 못하는 작업은 전처럼 GUARDRAIL_ERROR(재시도 가능)로 끝난다.

| reason | 뜻 |
| --- | --- |
| READY | 작업을 받을 수 있다 (AGENT_INPUT_GUARD=off·rules는 분류기 없이 READY) |
| STARTING | 아직 준비 중이거나 상태를 쓰지 않았다 |
| INVALID_MODE | AGENT_INPUT_GUARD가 off·model·rules가 아니다 (모든 작업이 모델 호출 없이 GUARDRAIL_ERROR) |
| INVALID_THRESHOLD | AGENT_INPUT_GUARD_THRESHOLD가 0과 1 사이의 숫자가 아니다 |
| MODEL_DIR_NOT_FOUND | 모델 폴더 경로가 없다 |
| MODEL_FILE_MISSING | model.onnx가 없다 |
| TOKENIZER_MISSING | tokenizer.json이 없다 |
| INIT_FAILED:<예외 종류> | 파일은 있으나 올리거나 추론하지 못했다 |
| FV_INIT_FAILED:<예외 종류> | 제품 사실 확인(AGENT_SUGGEST_FINAL_CHECK=fv18)을 준비하지 못했다 |
| FV_NOT_READY | 제품 사실 확인 프로세스가 죽었다 (다음 작업이 확인을 부르면 다시 띄운다) |
| SERVE_PROCESS_GONE | 상태를 쓴 심의 프로세스가 죽었다 (다음 작업이 오면 다시 띄운다) |
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

STATUS_PATH = Path(tempfile.gettempdir()) / "agent-worker-status.json"
PROC = Path("/proc")  # 리눅스(컨테이너)에서만 있다
READY, STARTING = "READY", "STARTING"


def uses_fv() -> bool:
    return os.environ.get("AGENT_SUGGEST_FINAL_CHECK", "").strip().lower() == "fv18"


def check_fv() -> tuple[bool, str]:
    """제품 사실 확인 프로세스를 띄워 한 번 답을 받는다."""
    if not uses_fv():
        return True, READY
    try:
        from src.guardrail.fv_policy import preflight
        preflight()
    except Exception as exc:  # noqa: BLE001 - 확인하지 못하는 문구는 작업마다 확인 필요로 남는다. 워커는 뜬다
        return False, f"FV_INIT_FAILED:{type(exc).__name__}"
    return True, READY


def check_guard(job_guard) -> tuple[bool, str]:
    """설정한 입력 가드레일을 실제로 쓸 수 있는지 본다. model 모드는 분류기를 올려 한 번 추론한다."""
    from src.guardrail import security_model
    from src.guardrail.job_guard import INVALID_MODE, guard_mode

    if guard_mode() == INVALID_MODE:  # 작업을 처리할 때 쓰는 것과 같은 판단
        return False, "INVALID_MODE"
    if job_guard is None or job_guard.mode != "model":
        return True, READY
    if security_model.THRESHOLD is None:
        return False, "INVALID_THRESHOLD"
    try:
        job_guard.model.score("준비 상태 확인")
    except Exception as exc:  # noqa: BLE001 - 어떤 이유든 검사하지 못하면 준비되지 않은 것이다
        model_dir = Path(os.environ.get("AGENT_INPUT_GUARD_MODEL_DIR") or security_model.DEFAULT_DIR)
        if not model_dir.is_dir():
            return False, "MODEL_DIR_NOT_FOUND"
        if not (model_dir / "model.onnx").is_file():
            return False, "MODEL_FILE_MISSING"
        if not (model_dir / "tokenizer.json").is_file():
            return False, "TOKENIZER_MISSING"
        return False, f"INIT_FAILED:{type(exc).__name__}"
    return True, READY


def write(ready: bool, reason: str) -> None:
    """상태를 남긴다. 쓰지 못해도 심의는 계속한다 (healthcheck만 실패한다)."""
    try:
        partial = STATUS_PATH.with_suffix(".tmp")
        partial.write_text(json.dumps({"ready": ready, "reason": reason, "pid": os.getpid()}), encoding="utf-8")
        partial.replace(STATUS_PATH)
    except OSError as exc:
        logger.warning("워커 준비 상태를 남기지 못했습니다 error=%s", type(exc).__name__)


def clear() -> None:
    """이전 실행이 남긴 상태를 지운다."""
    try:
        STATUS_PATH.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("워커 준비 상태를 지우지 못했습니다 error=%s", type(exc).__name__)


def report(job_guard) -> bool:
    ready, reason = check_guard(job_guard)
    if ready:
        ready, reason = check_fv()
    write(ready, reason)
    if ready:
        logger.info("워커 준비 상태 %s", reason)
    else:
        logger.error("워커가 준비되지 않았습니다 reason=%s", reason)
    return ready


def refresh(job_guard, ready: bool) -> bool:
    """작업 하나가 끝난 뒤의 상태. 제품 사실 확인 프로세스를 여기서 새로 띄우지 않는다."""
    if uses_fv():
        from src.guardrail.fv_runtime import is_ready
        if not is_ready():
            if ready:
                write(False, "FV_NOT_READY")
            return False
    return ready or report(job_guard)


def _alive(pid: int) -> bool:
    if not PROC.is_dir():
        return True  # 확인할 방법이 없는 환경
    try:
        stat = (PROC / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return stat.rpartition(")")[2].split()[:1] != ["Z"]


def read() -> tuple[bool, str]:
    try:
        status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        ready, reason, pid = bool(status["ready"]), str(status["reason"]), int(status["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return False, STARTING
    if not _alive(pid):
        return False, "SERVE_PROCESS_GONE"
    return ready, reason


def main() -> int:
    ready, reason = read()
    print(reason)
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
