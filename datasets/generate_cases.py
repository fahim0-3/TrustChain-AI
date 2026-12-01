"""Create a deterministic, non-sensitive 30-case policy/contradiction fixture set."""
import json
from pathlib import Path


def claim(field, value, source):
    return {"field_name": field, "value": value, "currency": "INR" if field in {"amount", "payment_amount"} else None, "evidence_id": source,
            "claim_id": f"claim-{source}", "verification_status": "unverified"}


def generate():
    cases = []
    for index in range(10):
        cases.append({"id": f"approve-{index:02}", "expected": "APPROVE", "claims": [
            claim("amount", 1000 + index, f"a{index}"), claim("vendor", f"Vendor {index}", f"v{index}"),
            claim("invoice_id", f"INV-{index:04}", f"i{index}")]})
    for index in range(5):
        cases.append({"id": f"reject-{index:02}", "expected": "REJECT", "claims": [
            claim("amount", 500, f"ra{index}"), claim("vendor", f"Reject Vendor {index}", f"rv{index}"),
            claim("invoice_id", f"R-{index:04}", f"ri{index}"), claim("category", "prohibited", f"rc{index}")]})
    for index in range(5):
        cases.append({"id": f"missing-{index:02}", "expected": "MANUAL_REVIEW", "claims": [
            claim("amount", 900, f"ma{index}")]})
    for index in range(5):
        cases.append({"id": f"conflict-{index:02}", "expected": "MANUAL_REVIEW", "claims": [
            claim("amount", 1000, f"ca{index}"), claim("payment_amount", 900, f"cp{index}"),
            claim("vendor", f"Conflict Vendor {index}", f"cv{index}"),
            claim("invoice_id", f"C-{index:04}", f"ci{index}")]})
    for index in range(5):
        cases.append({"id": f"approval-{index:02}", "expected": "MANUAL_REVIEW", "claims": [
            claim("amount", 25001 + index, f"ha{index}"), claim("vendor", f"High Vendor {index}", f"hv{index}"),
            claim("invoice_id", f"H-{index:04}", f"hi{index}")]})
    return cases


if __name__ == "__main__":
    destination = Path(__file__).with_name("synthetic_v1.jsonl")
    destination.write_text("".join(json.dumps(case, sort_keys=True) + "\n" for case in generate()), encoding="utf-8")
    print(f"Wrote {len(generate())} synthetic cases to {destination}")
