"""Keep reviewer-selected source identities across document uploads."""
from alembic import op
import sqlalchemy as sa

revision = "0004_persistent_sources"
down_revision = "0003_evidence_relations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("evidence_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("reference", sa.String(160), nullable=False, unique=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("evidence_source_bindings",
        sa.Column("evidence_id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("evidence_sources.id"), nullable=False))
    op.create_index("ix_evidence_source_bindings_source_id", "evidence_source_bindings", ["source_id"])


def downgrade():
    op.drop_table("evidence_source_bindings")
    op.drop_table("evidence_sources")
