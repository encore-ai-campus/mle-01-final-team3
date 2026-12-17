"""보고서의 "법무 검토 필요" 표시

- reports.legal_check_flags: 표시 이유 [{rule, message, evidenceIds}]. 판정(decision)은 바꾸지 않는다. 이미 있는 보고서는 [].

Revision ID: e5a3c7d92b14
Revises: d91f5b7c3e28
Create Date: 2026-12-17 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e5a3c7d92b14'
down_revision: Union[str, Sequence[str], None] = 'd91f5b7c3e28'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('reports', sa.Column('legal_check_flags', postgresql.JSONB(astext_type=sa.Text()),
                                       server_default=sa.text("'[]'::jsonb"), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('reports', 'legal_check_flags')
