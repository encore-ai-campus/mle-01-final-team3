"""사내 규칙: 규칙·규칙의 재료 사례·보고서 대조 결과

- company_rules: AI 초안과 법무가 승인한 규칙
- company_rule_cases: 초안을 만들 때 고른 사례
- rule_checks: 법무 검토 건마다 규칙과 대조한 결과
- 새 표라 이미 있는 데이터는 바뀌지 않는다.

Revision ID: f3a9c6e2d874
Revises: b7f2d4a91c06
Create Date: 2026-12-21 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f3a9c6e2d874'
down_revision: Union[str, Sequence[str], None] = 'b7f2d4a91c06'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    empty_list = sa.text("'[]'::jsonb")
    op.create_table(
        'company_rules',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('number', sa.Integer(), nullable=True),
        sa.Column('rule', sa.String(length=200), nullable=True),
        sa.Column('product_category', sa.String(length=32), nullable=True),
        sa.Column('phrases', postgresql.JSONB(), server_default=empty_list, nullable=False),
        sa.Column('law_refs', postgresql.JSONB(), server_default=empty_list, nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('attempt', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('error_code', sa.String(length=50), nullable=True),
        sa.Column('drop_reason', sa.String(length=200), nullable=True),
        sa.Column('created_by', sa.String(length=32), nullable=True),
        sa.Column('approved_by', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_company_rules_created_by_users')),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id'], name=op.f('fk_company_rules_approved_by_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_company_rules')),
        sa.UniqueConstraint('number', name=op.f('uq_company_rules_number')),
    )
    op.create_table(
        'company_rule_cases',
        sa.Column('rule_id', sa.String(length=32), nullable=False),
        sa.Column('submission_id', sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(['rule_id'], ['company_rules.id'], name=op.f('fk_company_rule_cases_rule_id_company_rules')),
        sa.ForeignKeyConstraint(['submission_id'], ['legal_submissions.id'], name=op.f('fk_company_rule_cases_submission_id_legal_submissions')),
        sa.PrimaryKeyConstraint('rule_id', 'submission_id', name=op.f('pk_company_rule_cases')),
    )
    op.create_index(op.f('ix_company_rule_cases_submission_id'), 'company_rule_cases', ['submission_id'], unique=False)
    op.create_table(
        'rule_checks',
        sa.Column('submission_id', sa.String(length=32), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('results', postgresql.JSONB(), server_default=empty_list, nullable=False),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['submission_id'], ['legal_submissions.id'], name=op.f('fk_rule_checks_submission_id_legal_submissions')),
        sa.PrimaryKeyConstraint('submission_id', name=op.f('pk_rule_checks')),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('rule_checks')
    op.drop_index(op.f('ix_company_rule_cases_submission_id'), table_name='company_rule_cases')
    op.drop_table('company_rule_cases')
    op.drop_table('company_rules')
