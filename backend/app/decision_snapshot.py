"""Immutable, hash-checked inputs for reproducible counterfactual decisions."""
import copy
import hashlib
from .ledger import canonical_json


def create_snapshot(case: dict, prior_invoices: list, reliability: dict) -> dict:
    payload = copy.deepcopy({"version": 1, "case": case,
                             "prior_invoices": prior_invoices, "reliability": reliability})
    return {"payload": payload, "sha256": hashlib.sha256(canonical_json(payload).encode()).hexdigest()}


def load_snapshot(report: dict) -> dict:
    snapshot = report.get("input_snapshot")
    if not snapshot:
        raise ValueError("This decision predates immutable snapshots. Analyze the case again before replaying.")
    payload = snapshot.get("payload")
    digest = hashlib.sha256(canonical_json(payload).encode()).hexdigest()
    if digest != snapshot.get("sha256") or not isinstance(payload, dict) or payload.get("version") != 1:
        raise ValueError("Decision input snapshot failed integrity verification")
    return copy.deepcopy(payload)
