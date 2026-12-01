import hashlib
import unittest

from app.ledger import GENESIS_HASH, build_ledger_record, canonical_json, verify_ledger_events


def legacy_event(sequence_no, previous_hash, event_type, entity_id, payload):
    event_hash = hashlib.sha256(
        f"{previous_hash}|{canonical_json(payload)}".encode()
    ).hexdigest()
    return {"sequence_no": sequence_no, "event_type": event_type, "entity_id": entity_id,
            "payload": payload, "previous_hash": previous_hash, "event_hash": event_hash}


def current_event(sequence_no, previous_hash, event_type, entity_id, payload):
    record, event_hash = build_ledger_record(
        previous_hash, sequence_no, event_type, entity_id, payload
    )
    return {"sequence_no": sequence_no, "event_type": event_type, "entity_id": entity_id,
            "payload": record, "previous_hash": previous_hash, "event_hash": event_hash}


class LedgerTests(unittest.TestCase):
    def setUp(self):
        first = legacy_event(1, GENESIS_HASH, "DECISION_RECORDED", "decision-1", {"decision": "REVIEW"})
        second = current_event(2, first["event_hash"], "OUTCOME_VERIFIED", "outcome-1", {"matches": False})
        self.events = [first, second]

    def test_verifies_legacy_and_metadata_bound_events_together(self):
        self.assertEqual(verify_ledger_events(self.events), {
            "valid": True, "checked_events": 2, "first_invalid": None,
        })

    def test_detects_payload_tampering(self):
        self.events[1]["payload"]["payload"]["matches"] = True
        result = verify_ledger_events(self.events)
        self.assertFalse(result["valid"])
        self.assertEqual(result["first_invalid"], 2)

    def test_detects_event_metadata_tampering(self):
        self.events[1]["event_type"] = "DECISION_RECORDED"
        result = verify_ledger_events(self.events)
        self.assertFalse(result["valid"])
        self.assertEqual(result["first_invalid"], 2)

    def test_detects_sequence_gaps(self):
        self.events[1]["sequence_no"] = 3
        result = verify_ledger_events(self.events)
        self.assertFalse(result["valid"])
        self.assertEqual(result["first_invalid"], 3)

    def test_non_object_payload_fails_verification_cleanly(self):
        self.events[1]["payload"] = ["tampered"]
        result = verify_ledger_events(self.events)
        self.assertFalse(result["valid"])
        self.assertEqual(result["first_invalid"], 2)


if __name__ == "__main__":
    unittest.main()
