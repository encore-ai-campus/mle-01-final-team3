"""검토 건에 내용량·소비기한 추가

- reviews.net_weight: 실제 내용량 (예: 400g). 선택, 없으면 null
- reviews.shelf_life: 실제 소비기한 (예: 제조일로부터 6개월). 선택, 없으면 null
- null 허용 칼럼이라 이미 있는 데이터는 바뀌지 않는다.

Revision ID: a8c2e5f1d397
Revises: f3a9c6e2d874
Create Date: 2026-12-30 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a8c2e5f1d397'
down_revision: Union[str, Sequence[str], None] = 'f3a9c6e2d874'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('reviews', sa.Column('net_weight', sa.String(length=100), nullable=True))
    op.add_column('reviews', sa.Column('shelf_life', sa.String(length=100), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('reviews', 'shelf_life')
    op.drop_column('reviews', 'net_weight')
