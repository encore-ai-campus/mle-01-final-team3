"""Single isolated FV interpreter per worker, serialized requests, bounded waits."""
import atexit
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import RLock

_lock = RLock()
_child = None
_io = ThreadPoolExecutor(max_workers=1)


def close():
    global _child
    with _lock:
        if _child is not None:
            _child.kill()
            _child.wait(timeout=5)
            _child.stdin.close()
            _child.stdout.close()
            _child = None


atexit.register(close)


def _exchange(child, payload):
    child.stdin.write(json.dumps(payload) + "\n")
    child.stdin.flush()
    return json.loads(child.stdout.readline())


def is_ready():
    # Only visible after the first successful response releases the lock.
    with _lock:
        return _child is not None and _child.poll() is None


def request(payload=None):
    global _child
    with _lock:
        if _child is None:
            env = {k: v for k, v in os.environ.items() if k.upper() in
                   {"PATH","SYSTEMROOT","WINDIR","TMP","TEMP","USERPROFILE","LOCALAPPDATA","HOME","LANG"}}
            _child = subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-m", "src.guardrail.fv_runtime"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8", env=env,
                cwd=Path(__file__).resolve().parents[2], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif _child.poll() is not None:
            close()
            raise RuntimeError("FV process exited")
        elif payload is None:
            return
        try:
            reply = _io.submit(_exchange, _child, payload).result(timeout=30)
            if not reply["ok"]:
                raise RuntimeError("FV verification unavailable")
            return tuple(reply["result"])
        except Exception:
            close()
            raise


def serve():
    from types import SimpleNamespace
    reply, sys.stdout = sys.stdout, sys.stderr
    from .fv_policy import _assess_local, _check_local, _functions_local, _warm_local
    _warm_local()
    for line in sys.stdin:
        try:
            data = json.loads(line)
            if not data:
                result = ()
            elif "functions" in data:
                result = _functions_local(data["text"], data["functions"])
            elif data.get("assess"):
                result = _assess_local(SimpleNamespace(**data["job"]), data["text"], data["facts"], data["skipped"])
            else:
                result = _check_local(SimpleNamespace(**data["job"]), data["text"], data["facts"],
                                      data["base"], data["skipped"])
            print(json.dumps({"ok": True, "result": result}), file=reply, flush=True)
        except Exception:
            print('{"ok":false}', file=reply, flush=True)


if __name__ == "__main__":
    serve()
