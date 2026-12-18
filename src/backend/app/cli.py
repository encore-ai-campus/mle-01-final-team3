"""운영용 명령. 첫 ADMIN 계정 만들기, 자료실 법령 사본 넣기.

실행 (src/backend 에서):
    uv run python -m app.cli create-admin --email admin@회사.com --name 관리자
    uv run python -m app.cli load-laws [--force]   # 법령 파일 지문이 바뀌었으면 다시 넣는다 (--force: 같아도 다시)

임시 비밀번호를 화면에 한 번만 보여 준다. 첫 로그인 후 비밀번호를 바꾸도록 안내된다.
"""

import argparse
import sys

from app.admin_users.service import create_user
from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.core.security import generate_temporary_password


def create_admin(email: str, name: str) -> tuple[str, str]:
    """ADMIN을 만들고 (userId, 임시 비밀번호)를 돌려준다."""
    password = generate_temporary_password()
    with SessionLocal() as db:
        user = create_user(db, name=name, email=email, role="ADMIN", password=password)
        db.commit()
        return user.id, password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="ADMIN 계정 만들기 (임시 비밀번호 발급)")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p_laws = sub.add_parser("load-laws", help="자료실 법령 원문 사본 넣기 (파일 지문이 바뀌었을 때만)")
    p_laws.add_argument("--force", action="store_true", help="지문이 같아도 다시 넣기")
    args = parser.parse_args(argv)

    if args.command == "load-laws":
        from app.library.laws import sync_laws

        result = sync_laws(force=args.force)
        print({"LOADED": "법령 사본을 새로 넣었습니다.", "UNCHANGED": "법령 파일이 바뀌지 않아 그대로 둡니다.",
               "MISSING": "법령 원문 파일이 없습니다 (LAW_DATA_DIR 확인).", "BUSY": "다른 곳에서 넣는 중입니다."}[result])
        return 1 if result == "MISSING" else 0

    if args.command == "create-admin":
        try:
            user_id, password = create_admin(args.email, args.name)
        except ApiError as e:
            print(f"실패: {e.message}", file=sys.stderr)
            return 1
        print(f"ADMIN 계정을 만들었습니다: {user_id} ({args.email})")
        print(f"임시 비밀번호: {password}")
        print("이 비밀번호는 다시 보여 주지 않습니다. 첫 로그인 후 바로 변경해 주세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
