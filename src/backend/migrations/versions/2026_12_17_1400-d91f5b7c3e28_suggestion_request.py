"""추천 요청 내용과 추가 제품 정보

- review_runs.suggest_request: 추천 요청 때 고른 강조할 내용·바탕 문구·추가 제품 정보. 추천 실행만, 이미 있는 실행은 null.
- reviews.additional_product_info: 추천받으면서 사용자가 보완한 제품 정보. 처음 제출한 내용은 바꾸지 않는다. 이미 있는 건은 {}.
- 추천 결과는 기존 review_runs.suggestion(JSONB)에 저장한다. 예전 {text, rationale, status} 행은 그대로 두고 읽을 때 바꾼다.

Revision ID: d91f5b7c3e28
Revises: c4e8a1f3b927
Create Date: 2026-12-17 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd91f5b7c3e28'
down_revision: Union[str, Sequence[str], None] = 'c4e8a1f3b927'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('review_runs', sa.Column('suggest_request', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('reviews', sa.Column('additional_product_info', postgresql.JSONB(astext_type=sa.Text()),
                                       server_default=sa.text("'{}'::jsonb"), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('reviews', 'additional_product_info')
    op.drop_column('review_runs', 'suggest_request')
