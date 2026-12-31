from __future__ import annotations

import sqlalchemy as schema
from alembic import op as operations

revision = "20261231_0200"
down_revision = "20261002_2201"
branch_labels = None
depends_on = None


def upgrade() -> None:
    operations.create_table(
        "provider_outages",
        schema.Column("id", schema.Integer(), primary_key=True, autoincrement=True, nullable=False),
        schema.Column("provider", schema.String(length=32), nullable=False),
        schema.Column("started_at", schema.DateTime(timezone=True), nullable=False),
        schema.Column("last_failure_at", schema.DateTime(timezone=True), nullable=False),
        schema.Column("ended_at", schema.DateTime(timezone=True), nullable=True),
        schema.Column("failed_call_count", schema.Integer(), nullable=False),
        schema.Column("successful_call_count", schema.Integer(), nullable=False),
    )
    operations.create_index("ix_provider_outages_provider", "provider_outages", ["provider"])


def downgrade() -> None:
    operations.drop_index("ix_provider_outages_provider", table_name="provider_outages")
    operations.drop_table("provider_outages")
