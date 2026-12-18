"""자료실: 법령 원문 사본·사례 묶음·사내 검토 규칙

- law_provisions: 현행 법령 조문 사본 (검색용). 백엔드가 켜질 때 법령 파일 지문이 바뀌었으면 다시 넣는다 (app/library/laws.py)
- law_imports: 마지막으로 넣은 파일 지문
- case_bundles: 사례 묶음. [규칙으로 등록]하면 같은 행이 사내 검토 규칙이 된다
- bundle_cases: 묶음에 든 사례 (법무 검토 요청 1건 = 사례 1건, 한 묶음에만)
- bundle_events: 묶음·규칙 변경 기록
- 검색 속도: pg_trgm 확장을 켜고 law_provisions.search_text에 GIN 색인을 건다
- 새 표라 이미 있는 데이터는 바뀌지 않는다.

Revision ID: b7f2d4a91c06
Revises: e5a3c7d92b14
Create Date: 2026-12-18 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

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
    op.create_table(
        'case_bundles',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('note', sa.String(length=300), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('expression', sa.String(length=200), nullable=True),
        sa.Column('meaning', sa.String(length=300), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('result', sa.String(length=32), nullable=True),
        sa.Column('provisions', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('in_training', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_by', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('registered_by', sa.String(length=32), nullable=True),
        sa.Column('registered_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_case_bundles_created_by_users')),
        sa.ForeignKeyConstraint(['registered_by'], ['users.id'], name=op.f('fk_case_bundles_registered_by_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_case_bundles')),
        sa.UniqueConstraint('name', name=op.f('uq_case_bundles_name')),
    )
    op.create_table(
        'bundle_cases',
        sa.Column('submission_id', sa.String(length=32), nullable=False),
        sa.Column('bundle_id', sa.String(length=32), nullable=False),
        sa.Column('added_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['bundle_id'], ['case_bundles.id'], name=op.f('fk_bundle_cases_bundle_id_case_bundles')),
        sa.ForeignKeyConstraint(['submission_id'], ['legal_submissions.id'], name=op.f('fk_bundle_cases_submission_id_legal_submissions')),
        sa.PrimaryKeyConstraint('submission_id', name=op.f('pk_bundle_cases')),
    )
    op.create_index(op.f('ix_bundle_cases_bundle_id'), 'bundle_cases', ['bundle_id'], unique=False)
    op.create_table(
        'bundle_events',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('bundle_id', sa.String(length=32), nullable=False),
        sa.Column('actor_id', sa.String(length=32), nullable=True),
        sa.Column('action', sa.String(length=32), nullable=False),
        sa.Column('detail', sa.String(length=300), nullable=True),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], name=op.f('fk_bundle_events_actor_id_users')),
        sa.ForeignKeyConstraint(['bundle_id'], ['case_bundles.id'], name=op.f('fk_bundle_events_bundle_id_case_bundles')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_bundle_events')),
    )
    op.create_index(op.f('ix_bundle_events_bundle_id'), 'bundle_events', ['bundle_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema. pg_trgm 확장은 다른 곳에서 쓸 수 있어 남겨 둔다."""
    op.drop_index(op.f('ix_bundle_events_bundle_id'), table_name='bundle_events')
    op.drop_table('bundle_events')
    op.drop_index(op.f('ix_bundle_cases_bundle_id'), table_name='bundle_cases')
    op.drop_table('bundle_cases')
    op.drop_table('case_bundles')
    op.drop_table('law_imports')
    op.drop_index('ix_law_provisions_search_trgm', table_name='law_provisions')
    op.drop_index('ix_law_provisions_doc_seq', table_name='law_provisions')
    op.drop_table('law_provisions')
