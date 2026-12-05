"""Generate deterministic, non-sensitive 100-case evaluation fixtures."""
import json
from pathlib import Path
from typing import Any


def claim(field: str, value: Any, source: str, currency: str | None = None) -> dict[str, Any]:
    return {"field_name": field, "value": value, "currency": currency,
            "evidence_id": source, "claim_id": f"claim-{source}",
            # These fixture values are independently known to the benchmark author.
            "verification_status": "verified"}


def complete_claims(index: int, amount: int = 1000, vendor: str | None = None,
                    invoice_id: str | None = None) -> list[dict[str, Any]]:
    vendor = vendor or f"Vendor {index}"
    invoice_id = invoice_id or f"INV-{index:04}"
    return [claim("amount", amount, f"amount-{index}", "INR"),
            claim("vendor", vendor, f"vendor-{index}"),
            claim("invoice_id", invoice_id, f"invoice-{index}")]


def make_case(case_id: str, expected: str, scenario: str, claims: list[dict[str, Any]], **extra) -> dict[str, Any]:
    return {"id": case_id, "expected": expected, "scenario": scenario, "claims": claims,
            "prior_invoices": [], "expected_contradiction": False,
            "expected_missing_evidence": False, "expected_policy_violation": False,
            **extra}


def generate() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for index in range(20):
        cases.append(make_case(f"approve-{index:02}", "APPROVE", "valid_invoice",
                               complete_claims(index, 1000 + index)))
    for index in range(15):
        claims = complete_claims(100 + index, 500 + index)
        claims.append(claim("category", "prohibited", f"category-{index}"))
        cases.append(make_case(f"reject-{index:02}", "REJECT", "prohibited_category", claims,
                               expected_policy_violation=True))
    for index in range(12):
        cases.append(make_case(f"missing-{index:02}", "MANUAL_REVIEW", "missing_core_evidence",
                               [claim("amount", 900 + index, f"missing-amount-{index}", "INR")],
                               expected_missing_evidence=True))
    for index in range(12):
        claims = complete_claims(200 + index, 1000)
        claims.append(claim("payment_amount", 900, f"conflict-payment-{index}", "INR"))
        cases.append(make_case(f"conflict-{index:02}", "MANUAL_REVIEW", "amount_conflict", claims,
                               expected_contradiction=True))
    for index in range(10):
        cases.append(make_case(f"approval-{index:02}", "MANUAL_REVIEW", "missing_manager_approval",
                               complete_claims(300 + index, 25001 + index),
                               expected_missing_evidence=True))
    for index in range(10):
        vendor, invoice_id = f"Repeat Vendor {index}", f"DUP-{index:04}"
        cases.append(make_case(f"duplicate-{index:02}", "MANUAL_REVIEW", "duplicate_invoice",
                               complete_claims(400 + index, 1200, vendor, invoice_id),
                               prior_invoices=[{"case_id": f"prior-{index}", "vendor": vendor,
                                                "invoice_id": invoice_id}],
                               expected_contradiction=True))
    for index in range(5):
        claims = complete_claims(500 + index)
        claims.extend([claim("date", "2026-11-01", f"date-old-{index}"),
                       claim("date", "2026-11-02", f"date-new-{index}")])
        cases.append(make_case(f"temporal-{index:02}", "MANUAL_REVIEW", "date_conflict", claims,
                               expected_contradiction=True))
    for index in range(5):
        claims = [claim("amount", "500.00", f"currency-usd-{index}", "USD"),
                  claim("payment_amount", "500.00", f"currency-inr-{index}", "INR"),
                  claim("vendor", f"Currency Vendor {index}", f"currency-vendor-{index}"),
                  claim("invoice_id", f"FX-{index:04}", f"currency-invoice-{index}")]
        cases.append(make_case(f"currency-{index:02}", "MANUAL_REVIEW", "currency_conflict", claims,
                               expected_contradiction=True))
    for index in range(6):
        cases.append(make_case(f"feedback-{index:02}", "APPROVE", "verified_feedback_error",
                               complete_claims(600 + index, 1800 + index),
                               verified_outcome="REJECT"))
    for index in range(5):
        cases.append(make_case(f"policy-unavailable-{index:02}", "MANUAL_REVIEW",
                               "policy_bundle_unavailable", complete_claims(700 + index, 2100 + index),
                               policy_bundle_available=False, expected_policy_unavailable=True))
    return cases


if __name__ == "__main__":
    destination = Path(__file__).with_name("synthetic_v2.jsonl")
    generated = generate()
    destination.write_text("".join(json.dumps(case, sort_keys=True) + "\n" for case in generated), encoding="utf-8")
    print(f"Wrote {len(generated)} synthetic cases to {destination}")
