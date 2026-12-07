"""`.env`에서 같은 이름이 여러 번 나오는 항목을 찾는다 (읽기 전용, 파일을 바꾸지 않는다).

python-dotenv는 같은 이름이 여러 번 나오면 마지막 값을 쓴다. 그래서 위에 둔 값이 조용히 무시된다.
값은 출력하지 않는다. 주소(…_URL, …_NAME 등 민감하지 않은 항목)만 `--show-urls`로 호스트까지 보여 준다.

  uv run python scripts/check_env_duplicates.py [--env-file .env] [--show-urls]
중복이 있으면 종료 코드 1.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
SECRET_WORDS = ("KEY", "PASSWORD", "TOKEN", "SECRET", "DATABASE_URL")


def find_duplicates(text: str) -> dict[str, list[tuple[int, str]]]:
    """이름 -> [(줄 번호, 값)]. 두 번 이상 나온 이름만."""
    seen: dict[str, list[tuple[int, str]]] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        match = LINE.match(line)
        if match:
            seen.setdefault(match.group(1), []).append((number, match.group(2).strip().strip("'\"")))
    return {name: rows for name, rows in seen.items() if len(rows) > 1}


def describe(name: str, value: str, show_urls: bool) -> str:
    if any(word in name for word in SECRET_WORDS):
        return "<비밀 값, 출력하지 않음>"
    if show_urls and "://" in value:
        parts = urlsplit(value)
        return f"{parts.scheme}://{parts.hostname}{':' + str(parts.port) if parts.port else ''}{parts.path}"
    return f"<값 {len(value)}자>"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--show-urls", action="store_true", help="비밀이 아닌 주소 항목은 호스트·경로까지 보여 준다")
    args = parser.parse_args(argv)
    duplicates = find_duplicates(args.env_file.read_text(encoding="utf-8"))
    if not duplicates:
        print("중복된 항목이 없습니다.")
        return 0
    for name, rows in duplicates.items():
        print(f"{name}: {len(rows)}번 나옴. 적용되는 값은 마지막 줄({rows[-1][0]}행)입니다.")
        for number, value in rows:
            print(f"  {number}행 {describe(name, value, args.show_urls)}")
        same = len({value for _, value in rows}) == 1
        print("  값이 모두 같음" if same else "  값이 서로 다름: 쓰지 않을 줄은 지우거나 맨 앞에 #을 붙이세요")
    return 1


if __name__ == "__main__":
    sys.exit(main())
