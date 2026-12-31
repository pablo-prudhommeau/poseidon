from __future__ import annotations

import sqlalchemy as schema
from alembic import op as operations

revision = "20270101_0000"
down_revision = "20261231_0200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    operations.add_column("aave_dca_strategies", schema.Column("native_gas_alerted_missing_avax", schema.Float(), nullable=True))
    operations.add_column("aave_dca_strategies", schema.Column("native_gas_alerted_covered_order_count", schema.Integer(), nullable=True))


def downgrade() -> None:
    operations.drop_column("aave_dca_strategies", "native_gas_alerted_covered_order_count")
    operations.drop_column("aave_dca_strategies", "native_gas_alerted_missing_avax")
