"""add variety to range_prices

Revision ID: c3d8e1f5a9b2
Revises: b7a1c4d9e2f0
Create Date: 2026-12-13

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3d8e1f5a9b2'
down_revision: Union[str, Sequence[str], None] = 'b7a1c4d9e2f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD = ['period_start', 'commodity_id', 'market_id', 'price_type', 'source']


def _drop_unique() -> None:
    for c in sa.inspect(op.get_bind()).get_unique_constraints('range_prices'):
        op.drop_constraint(c['name'], 'range_prices', type_='unique')


def upgrade() -> None:
    op.add_column('range_prices',
                  sa.Column('variety', sa.String(length=30), server_default='', nullable=False))
    _drop_unique()
    op.create_unique_constraint('uq_range_prices_row', 'range_prices', [*OLD, 'variety'])


def downgrade() -> None:
    _drop_unique()
    op.drop_column('range_prices', 'variety')
    op.create_unique_constraint(None, 'range_prices', OLD)
