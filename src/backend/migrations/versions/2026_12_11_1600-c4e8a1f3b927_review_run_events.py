"""review_run_events: 심의 진행 기록 (실시간 경로 추적)

- Agent가 심의 중에 보내는 진행 기록(검색어 확장·후보 검색·법령 탐색·근거 확정·AI 판정)을 실행별 순번으로 저장한다.
- 화면은 GET /api/v1/review-runs/{runId}/events로 받은 순서대로 그린다. 계약: docs/백엔드/실시간_경로추적_진행기록_계약.md
- 새 표라 이미 있는 데이터는 바뀌지 않는다.

Revision ID: c4e8a1f3b927
Revises: a7c2e19f4b06
Create Date: 2026-12-11 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c4e8a1f3b927'
down_revision: Union[str, Sequence[str], None] = 'a7c2e19f4b06'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'review_run_events',
        sa.Column('run_id', sa.String(length=32), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('step', sa.String(length=32), nullable=False),
        sa.Column('kind', sa.String(length=32), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['run_id'], ['review_runs.id'], ),
        sa.PrimaryKeyConstraint('run_id', 'seq'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('review_run_events')
