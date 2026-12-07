"""Canonical hash-chain helpers with compatibility for legacy payload-only entries."""
import hashlib
import json
from typing import Any

GENESIS_HASH = "0" * 64


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_ledger_record(previous_hash: str, sequence_no: int, event_type: str,
                        entity_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], str]:
    record = {"_ledger_hash_version": 2, "sequence_no": sequence_no,
              "event_type": event_type, "entity_id": entity_id, "payload": payload}
    event_hash = hashlib.sha256(f"{previous_hash}|{canonical_json(record)}".encode()).hexdigest()
    return record, event_hash


def build_organization_ledger_record(previous_hash: str, sequence_no: int, organization_id: str,
                                     event_type: str, entity_id: str,
                                     payload: dict[str, Any]) -> tuple[dict[str, Any], str]:
    record = {"_organization_ledger_hash_version": 1, "organization_id": organization_id,
              "sequence_no": sequence_no, "event_type": event_type,
              "entity_id": entity_id, "payload": payload}
    event_hash = hashlib.sha256(f"{previous_hash}|{canonical_json(record)}".encode()).hexdigest()
    return record, event_hash


def verify_organization_ledger_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    previous_hash = GENESIS_HASH
    organization_id = events[0]["organization_id"] if events else None
    for expected_sequence, event in enumerate(events, start=1):
        _, expected_hash = build_organization_ledger_record(
            previous_hash, expected_sequence, event["organization_id"], event["event_type"],
            event["entity_id"], event["payload"],
        )
        if (event["organization_id"] != organization_id
                or event["organization_sequence_no"] != expected_sequence
                or event["organization_previous_hash"] != previous_hash
                or event["organization_event_hash"] != expected_hash):
            return {"valid": False, "checked_events": expected_sequence - 1,
                    "first_invalid": event["organization_sequence_no"]}
        previous_hash = expected_hash
    return {"valid": True, "checked_events": len(events), "first_invalid": None}


def verify_ledger_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    previous_hash = GENESIS_HASH
    for expected_sequence, event in enumerate(events, start=1):
        record = event["payload"]
        if not isinstance(record, dict):
            return {"valid": False, "checked_events": expected_sequence - 1,
                    "first_invalid": event["sequence_no"]}
        version = record.get("_ledger_hash_version")
        metadata_mismatch = version == 2 and (
            record.get("sequence_no") != event["sequence_no"]
            or record.get("event_type") != event["event_type"]
            or record.get("entity_id") != event["entity_id"]
        )
        if version not in (None, 2):
            metadata_mismatch = True
        expected_hash = hashlib.sha256(
            f"{previous_hash}|{canonical_json(record)}".encode()
        ).hexdigest()
        if (event["sequence_no"] != expected_sequence or event["previous_hash"] != previous_hash
                or event["event_hash"] != expected_hash or metadata_mismatch):
            return {"valid": False, "checked_events": expected_sequence - 1,
                    "first_invalid": event["sequence_no"]}
        previous_hash = expected_hash
    return {"valid": True, "checked_events": len(events), "first_invalid": None}
