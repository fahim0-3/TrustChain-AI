from alembic import op
import sqlalchemy as sa

revision = "0006_rbac_tenants"
down_revision = "0005_review_queue"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("cases", sa.Column("organization_id", sa.String(80), nullable=True))
    op.add_column("cases", sa.Column("created_by", sa.String(120), nullable=True))
    op.create_index("ix_cases_organization_id", "cases", ["organization_id"])
    op.create_index("ix_cases_created_by", "cases", ["created_by"])
    op.execute("UPDATE cases SET organization_id = 'demo' WHERE organization_id IS NULL")
    op.alter_column("cases", "organization_id", nullable=False, server_default="demo")
    op.add_column("ledger_events", sa.Column("organization_id", sa.String(80), nullable=True))
    op.create_index("ix_ledger_events_organization_id", "ledger_events", ["organization_id"])
    op.execute("UPDATE ledger_events SET organization_id = 'demo' WHERE organization_id IS NULL")
    op.alter_column("ledger_events", "organization_id", nullable=False, server_default="demo")
    op.add_column("evidence_sources", sa.Column("organization_id", sa.String(80), nullable=True))
    op.create_index("ix_evidence_sources_organization_id", "evidence_sources", ["organization_id"])
    op.execute("UPDATE evidence_sources SET organization_id = 'demo' WHERE organization_id IS NULL")
    op.alter_column("evidence_sources", "organization_id", nullable=False, server_default="demo")


def downgrade():
    op.drop_index("ix_evidence_sources_organization_id", table_name="evidence_sources")
    op.drop_column("evidence_sources", "organization_id")
    op.drop_index("ix_ledger_events_organization_id", table_name="ledger_events")
    op.drop_column("ledger_events", "organization_id")
    op.drop_index("ix_cases_created_by", table_name="cases")
    op.drop_index("ix_cases_organization_id", table_name="cases")
    op.drop_column("cases", "created_by")
    op.drop_column("cases", "organization_id")
