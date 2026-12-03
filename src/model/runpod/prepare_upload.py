"""RunPod에 올릴 파일을 한 폴더(tmp/runpod-upload)에 모은다 (가이드 10.1절).

- 실행 스크립트(run.sh, train_judge.py, eval_judge.py, eval_judge_vllm.py)와 현재 저장소의 위반 코드 목록(codes.py), 기준 커밋(source-commit.txt)
- 운영 판정 응답 스키마(prediction_schema.json = fixed_review.Prediction.model_json_schema()). eval_judge_vllm.py가 vLLM에 그대로 보낸다
- 변환된 JSONL(tmp/finetune의 *.jsonl과 .manifest.json)
- 모든 파일의 sha256(SHA256SUMS). Linux에서 읽는 파일이라 줄바꿈은 LF로 맞춘다.
사용: uv run python -m src.model.runpod.prepare_upload   (이후 폴더째 scp로 올린다)
"""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from src.supervisor.fixed_review import Prediction

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
SCRIPTS = ("run.sh", "train_judge.py", "eval_judge.py", "eval_judge_vllm.py")
CODES = ROOT / "src" / "backend" / "app" / "reviews" / "codes.py"


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def source_commit() -> str:
    options = {"cwd": ROOT, "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "check": True}
    head = subprocess.run(["git", "rev-parse", "HEAD"], **options).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], **options).stdout.strip()
    return head + ("  (커밋 안 된 변경 있음)" if dirty else "")


def prepare(out: Path, data_dir: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name in SCRIPTS:
        (out / name).write_bytes(lf((HERE / name).read_bytes()))
        written.append(out / name)
    (out / "codes.py").write_bytes(lf(CODES.read_bytes()))
    (out / "source-commit.txt").write_text(source_commit() + "\n", encoding="utf-8", newline="\n")
    (out / "prediction_schema.json").write_text(
        json.dumps(Prediction.model_json_schema(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    written += [out / "codes.py", out / "source-commit.txt", out / "prediction_schema.json"]
    for path in sorted(data_dir.glob("*.jsonl")) + sorted(data_dir.glob("*.manifest.json")):
        (out / path.name).write_bytes(path.read_bytes())
        written.append(out / path.name)
    lines = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in written]
    (out / "SHA256SUMS").write_text("".join(lines), encoding="utf-8", newline="\n")
    return written + [out / "SHA256SUMS"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "tmp" / "runpod-upload")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "tmp" / "finetune")
    args = parser.parse_args()
    files = prepare(args.out, args.data_dir)
    for path in files:
        print(f"{path.stat().st_size:>8}  {path.name}")
    print(f"\n{len(files)}개 파일 → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
