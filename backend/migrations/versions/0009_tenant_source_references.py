"""Allow organizations to register the same external source reference independently."""
from alembic import op


revision = "0009_tenant_source_references"
down_revision = "0008_shared_rate_limit_buckets"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("evidence_sources_reference_key", "evidence_sources", type_="unique")
    op.create_unique_constraint("uq_evidence_source_org_reference", "evidence_sources",
                                ["organization_id", "reference"])


def downgrade():
    op.drop_constraint("uq_evidence_source_org_reference", "evidence_sources", type_="unique")
    op.create_unique_constraint("evidence_sources_reference_key", "evidence_sources", ["reference"])
