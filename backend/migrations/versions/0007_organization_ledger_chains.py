"""Add independent, organization-scoped ledger chains."""
import hashlib
import json

from alembic import op
import sqlalchemy as sa


revision = "0007_organization_ledger_chains"
down_revision = "0006_rbac_tenants"
branch_labels = None
depends_on = None

GENESIS = "0" * 64


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def organization_hash(previous_hash, sequence_no, organization_id, event_type, entity_id, payload):
    record = {"_organization_ledger_hash_version": 1, "organization_id": organization_id,
              "sequence_no": sequence_no, "event_type": event_type,
              "entity_id": entity_id, "payload": payload}
    digest = hashlib.sha256(f"{previous_hash}|{canonical_json(record)}".encode()).hexdigest()
    return record, digest


def upgrade():
    op.add_column("ledger_events", sa.Column("organization_sequence_no", sa.Integer(), nullable=True))
    op.add_column("ledger_events", sa.Column("organization_previous_hash", sa.String(64), nullable=True))
    op.add_column("ledger_events", sa.Column("organization_event_hash", sa.String(64), nullable=True))
    bind = op.get_bind()
    sequence_by_org = {}
    previous_by_org = {}
    updates = []
    rows = bind.execute(sa.text(
        "SELECT sequence_no, event_type, organization_id, entity_id, payload_canonical_json "
        "FROM ledger_events ORDER BY sequence_no"
    )).mappings().yield_per(1000)
    for row in rows:
        organization_id = row["organization_id"]
        sequence_no = sequence_by_org.get(organization_id, 0) + 1
        previous_hash = previous_by_org.get(organization_id, GENESIS)
        payload = json.loads(row["payload_canonical_json"])
        _, event_hash = organization_hash(previous_hash, sequence_no, organization_id,
                                          row["event_type"], row["entity_id"], payload)
        updates.append({"global_sequence_no": row["sequence_no"],
                        "organization_sequence_no": sequence_no,
                        "organization_previous_hash": previous_hash,
                        "organization_event_hash": event_hash})
        sequence_by_org[organization_id] = sequence_no
        previous_by_org[organization_id] = event_hash
        if len(updates) == 1000:
            bind.execute(sa.text(
                "UPDATE ledger_events SET organization_sequence_no = :organization_sequence_no, "
                "organization_previous_hash = :organization_previous_hash, "
                "organization_event_hash = :organization_event_hash "
                "WHERE sequence_no = :global_sequence_no"
            ), updates)
            updates.clear()
    if updates:
        bind.execute(sa.text(
            "UPDATE ledger_events SET organization_sequence_no = :organization_sequence_no, "
            "organization_previous_hash = :organization_previous_hash, "
            "organization_event_hash = :organization_event_hash "
            "WHERE sequence_no = :global_sequence_no"
        ), updates)
    op.alter_column("ledger_events", "organization_sequence_no", nullable=False)
    op.alter_column("ledger_events", "organization_previous_hash", nullable=False)
    op.alter_column("ledger_events", "organization_event_hash", nullable=False)
    op.create_unique_constraint("uq_ledger_org_sequence", "ledger_events",
                                ["organization_id", "organization_sequence_no"])


def downgrade():
    op.drop_constraint("uq_ledger_org_sequence", "ledger_events", type_="unique")
    op.drop_column("ledger_events", "organization_event_hash")
    op.drop_column("ledger_events", "organization_previous_hash")
    op.drop_column("ledger_events", "organization_sequence_no")
