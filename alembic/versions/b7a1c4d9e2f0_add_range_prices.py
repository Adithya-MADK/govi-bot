"""add range_prices for HARTI min-max prices

Revision ID: b7a1c4d9e2f0
Revises: 92f02c7e3ed0
Create Date: 2026-12-13

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7a1c4d9e2f0'
down_revision: Union[str, Sequence[str], None] = '92f02c7e3ed0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'range_prices',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('period_start', sa.Date(), nullable=False),
        sa.Column('period_end', sa.Date(), nullable=False),
        sa.Column('commodity_id', sa.Integer(), sa.ForeignKey('commodities.id'), nullable=False),
        sa.Column('market_id', sa.Integer(), sa.ForeignKey('markets.id'), nullable=False),
        sa.Column('price_type', sa.String(length=10), nullable=False),
        sa.Column('unit', sa.String(length=20), nullable=False),
        sa.Column('min_price', sa.Numeric(10, 2), nullable=False),
        sa.Column('max_price', sa.Numeric(10, 2), nullable=False),
        sa.Column('source', sa.String(length=30), nullable=False),
        sa.Column('document_id', sa.Integer(), sa.ForeignKey('source_documents.id'), nullable=False),
        sa.UniqueConstraint('period_start', 'commodity_id', 'market_id', 'price_type', 'source'),
    )
    op.create_index('ix_range_prices_commodity_market', 'range_prices',
                    ['commodity_id', 'market_id', 'period_start'])
    op.create_index(op.f('ix_range_prices_document_id'), 'range_prices', ['document_id'])


def downgrade() -> None:
    op.drop_table('range_prices')
