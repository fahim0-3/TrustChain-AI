"""Persist review queue assignment and resolution state."""
from alembic import op
import sqlalchemy as sa

revision = "0005_review_queue"
down_revision = "0004_persistent_sources"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("cases", sa.Column("review_status", sa.String(20), nullable=False, server_default="OPEN"))
    op.add_column("cases", sa.Column("assigned_to", sa.String(120), nullable=True))
    op.add_column("cases", sa.Column("review_note", sa.Text(), nullable=False, server_default=""))
    op.add_column("cases", sa.Column("review_updated_at", sa.DateTime(timezone=True), nullable=False,
                                      server_default=sa.func.now()))
    op.create_index("ix_cases_review_status", "cases", ["review_status"])


def downgrade():
    op.drop_index("ix_cases_review_status", table_name="cases")
    op.drop_column("cases", "review_updated_at")
    op.drop_column("cases", "review_note")
    op.drop_column("cases", "assigned_to")
    op.drop_column("cases", "review_status")
