"""자료실: 법령 원문 사본

- law_provisions: 현행 법령 조문 사본 (검색용). 백엔드가 켜질 때 법령 파일 지문이 바뀌었으면 다시 넣는다 (app/library/laws.py)
- law_imports: 마지막으로 넣은 파일 지문
- 검색 속도: pg_trgm 확장을 켜고 law_provisions.search_text에 GIN 색인을 건다
- 새 표라 이미 있는 데이터는 바뀌지 않는다.

Revision ID: b7f2d4a91c06
Revises: e5a3c7d92b14
Create Date: 2026-12-18 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b7f2d4a91c06'
down_revision: Union[str, Sequence[str], None] = 'e5a3c7d92b14'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        'law_provisions',
        sa.Column('id', sa.String(length=120), nullable=False),
        sa.Column('document_id', sa.String(length=80), nullable=False),
        sa.Column('doc_title', sa.String(length=300), nullable=False),
        sa.Column('doc_kind', sa.String(length=32), nullable=False),
        sa.Column('ref', sa.String(length=120), nullable=False),
        sa.Column('heading', sa.String(length=300), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('depth', sa.Integer(), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('group_id', sa.String(length=120), nullable=False),
        sa.Column('search_text', sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_law_provisions')),
    )
    op.create_index('ix_law_provisions_doc_seq', 'law_provisions', ['document_id', 'seq'], unique=False)
    op.create_index('ix_law_provisions_search_trgm', 'law_provisions', ['search_text'], unique=False,
                    postgresql_using='gin', postgresql_ops={'search_text': 'gin_trgm_ops'})
    op.create_table(
        'law_imports',
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('row_count', sa.Integer(), nullable=False),
        sa.Column('loaded_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('name', name=op.f('pk_law_imports')),
    )


def downgrade() -> None:
    """Downgrade schema. pg_trgm 확장은 다른 곳에서 쓸 수 있어 남겨 둔다."""
    op.drop_table('law_imports')
    op.drop_index('ix_law_provisions_search_trgm', table_name='law_provisions')
    op.drop_index('ix_law_provisions_doc_seq', table_name='law_provisions')
    op.drop_table('law_provisions')
