"""Persist evidence graph relations."""
from alembic import op
import sqlalchemy as sa

revision = "0003_evidence_relations"
down_revision = "0002_domain_tables"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("evidence_relations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("relation_type", sa.String(40), nullable=False),
        sa.Column("evidence_id", sa.String(36), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    for name in ("case_id", "source_id", "target_id"):
        op.create_index(f"ix_evidence_relations_{name}", "evidence_relations", [name])
    op.create_unique_constraint("uq_evidence_relation", "evidence_relations", ["case_id", "source_id", "target_id", "relation_type"])

def downgrade():
    op.drop_table("evidence_relations")
