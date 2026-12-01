"""Create domain extension tables for evidence, audit, feedback and replay."""
from alembic import op
from app.database import Base
from app import models  # noqa: F401

revision = "0002_domain_tables"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None

TABLES = ("document_chunks", "entities", "policy_evaluations", "contradictions", "audits", "outcomes", "attributions", "source_reliability", "replays")

def upgrade():
    bind = op.get_bind()
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    for name in TABLES:
        Base.metadata.tables[name].create(bind, checkfirst=True)
    op.execute("CREATE INDEX IF NOT EXISTS ix_document_chunks_lexical_tsv ON document_chunks USING GIN (lexical_tsv)")

def downgrade():
    bind = op.get_bind()
    for name in reversed(TABLES):
        Base.metadata.tables[name].drop(bind, checkfirst=True)
