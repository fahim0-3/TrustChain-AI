"""Persist production API rate-limit counters across workers and restarts."""
from alembic import op
import sqlalchemy as sa


revision = "0008_shared_rate_limit_buckets"
down_revision = "0007_organization_ledger_chains"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "api_rate_limit_buckets",
        sa.Column("client_key", sa.String(64), primary_key=True),
        sa.Column("minute_window", sa.Integer(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("api_rate_limit_buckets")
