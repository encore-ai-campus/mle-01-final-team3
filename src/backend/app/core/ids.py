"""ID 생성. 모든 테이블의 ID는 이 함수 하나로 만든다.

형식: 접두어_순번  예) usr_001, revw_001 (팀 결정: 배포 후에도 순번을 그대로 쓴다)

접두어 (팀 합의): usr(users), revw(reviews), run(review_runs),
               att(attachments), sub(legal_submissions), ntf(notifications), log(activity_logs)
               bnd(case_bundles), bev(bundle_events) — 자료실
"""

import re

from sqlalchemy import text
from sqlalchemy.orm import Session

_PREFIX = re.compile(r"^[a-z]{2,8}$")


def new_id(db: Session, prefix: str) -> str:
    if not _PREFIX.match(prefix):
        raise ValueError(f"잘못된 ID 접두어: {prefix}")
    # 접두어마다 PostgreSQL 시퀀스(번호표 기계)를 하나씩 둔다. 동시에 요청해도 번호가 겹치지 않는다.
    seq = f"id_seq_{prefix}"
    # 두 문장을 한 번에 보내 DB 왕복을 1번으로 줄인다 (psycopg2는 마지막 문장의 결과를 준다).
    n = db.execute(text(f"CREATE SEQUENCE IF NOT EXISTS {seq}; SELECT nextval('{seq}')")).scalar_one()
    return f"{prefix}_{n:03d}"
