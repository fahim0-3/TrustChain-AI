"""Initial TrustChain foundation tables."""
from alembic import op
import sqlalchemy as sa

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("cases", sa.Column("id", sa.String(36), primary_key=True), sa.Column("title", sa.String(160), nullable=False), sa.Column("claim_type", sa.String(80), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("documents", sa.Column("id", sa.String(36), primary_key=True), sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False), sa.Column("filename", sa.String(255), nullable=False), sa.Column("mime_type", sa.String(120), nullable=False), sa.Column("storage_key", sa.String(512), nullable=False), sa.Column("sha256", sa.String(64), nullable=False), sa.Column("page_count", sa.Integer()), sa.Column("extraction_status", sa.String(40), nullable=False), sa.Column("metadata_json", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_documents_case_id", "documents", ["case_id"]); op.create_index("ix_documents_sha256", "documents", ["sha256"])
    op.create_table("claims", sa.Column("id", sa.String(36), primary_key=True), sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False), sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL")), sa.Column("field_name", sa.String(100), nullable=False), sa.Column("normalized_value_json", sa.JSON(), nullable=False), sa.Column("raw_text", sa.Text(), nullable=False), sa.Column("source_locator_json", sa.JSON(), nullable=False), sa.Column("extraction_confidence", sa.Float(), nullable=False), sa.Column("verification_status", sa.String(30), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_claims_case_id", "claims", ["case_id"]); op.create_index("ix_claims_field_name", "claims", ["field_name"])
    op.create_table("policies", sa.Column("id", sa.String(36), primary_key=True), sa.Column("policy_key", sa.String(80), nullable=False), sa.Column("version", sa.Integer(), nullable=False), sa.Column("name", sa.String(200), nullable=False), sa.Column("definition_json", sa.JSON(), nullable=False), sa.Column("content_hash", sa.String(64), nullable=False), sa.Column("status", sa.String(30), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_policies_policy_key", "policies", ["policy_key"])
    op.create_table("decisions", sa.Column("id", sa.String(36), primary_key=True), sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False), sa.Column("decision", sa.String(30), nullable=False), sa.Column("report_json", sa.JSON(), nullable=False), sa.Column("trust_score", sa.Float(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_decisions_case_id", "decisions", ["case_id"])
    op.create_table("ledger_events", sa.Column("sequence_no", sa.Integer(), primary_key=True, autoincrement=True), sa.Column("event_type", sa.String(80), nullable=False), sa.Column("entity_id", sa.String(36), nullable=False), sa.Column("payload_canonical_json", sa.Text(), nullable=False), sa.Column("previous_hash", sa.String(64), nullable=False), sa.Column("event_hash", sa.String(64), nullable=False, unique=True), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_ledger_events_entity_id", "ledger_events", ["entity_id"])

def downgrade():
    op.drop_table("ledger_events"); op.drop_index("ix_decisions_case_id", table_name="decisions"); op.drop_table("decisions"); op.drop_index("ix_policies_policy_key", table_name="policies"); op.drop_table("policies"); op.drop_index("ix_claims_field_name", table_name="claims"); op.drop_index("ix_claims_case_id", table_name="claims"); op.drop_table("claims"); op.drop_index("ix_documents_sha256", table_name="documents"); op.drop_index("ix_documents_case_id", table_name="documents"); op.drop_table("documents"); op.drop_table("cases")
