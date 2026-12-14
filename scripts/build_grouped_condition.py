"""판정 실험 조건 파일(prompt/completion JSONL)에 grouped·linked 프롬프트 변형을 입힌다.

같은 검색 결과로 "묶기 전(A)"과 "묶은 후(grouped)"를 나란히 재기 위한 것이다. 근거 목록·정답(completion)은
그대로 두고 prompt만 바꾸므로 응답 스키마도 같다.

    python -m scripts.build_grouped_condition \\
        --in  data/.../conditions/eval-retrieved.jsonl \\
        --out data/.../conditions_grouped/eval-retrieved.jsonl [--variant linked]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.supervisor.experiment_options import apply_prompt_variant


def grouped_rows(rows: list[dict], variant: str = "grouped") -> list[dict]:
    return [{**row, "prompt": apply_prompt_variant(row["prompt"], variant)} for row in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--in", dest="source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--variant", choices=("grouped", "linked"), default="grouped")
    args = parser.parse_args(argv)
    if args.out.resolve() == args.source.resolve():
        parser.error("--out must differ from --in")
    with args.source.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as handle:
        for row in grouped_rows(rows, args.variant):
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)} rows -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
