"""reviews.recognition_no: 기능성원료 인정번호

- 건강기능식품 검토 건에서 마케팅 담당자가 넣는 인정번호. YYYY-N으로 바꿔 저장한다 (예: 2023-40).
- Agent 작업 요청의 recognitionNo로 전달되고, Agent는 이 번호로 개별인정형 제품 사실(PRODUCT_FACT)을 조회한다.
- 선택 칸이라 이미 있는 검토 건은 null로 둔다.

Revision ID: a7c2e19f4b06
Revises: 3b7e1c9a2d40
Create Date: 2026-12-02 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a7c2e19f4b06'
down_revision: Union[str, Sequence[str], None] = '3b7e1c9a2d40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('reviews', sa.Column('recognition_no', sa.String(length=20), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('reviews', 'recognition_no')
