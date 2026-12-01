"""Deterministic candidate checks. No document text is executable policy."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import combinations


def _number(value):
    try:
        return Decimal(str(value).replace(",", ""))
    except (InvalidOperation, TypeError):
        return None


def detect(claims: list[dict], prior_invoices: list[dict] | None = None, tolerance: Decimal = Decimal("0")) -> list[dict]:
    by_field = defaultdict(list)
    for claim in claims:
        by_field[claim["field_name"]].append(claim)
    findings = []

    def add(kind, severity, first, second, rationale):
        findings.append({"type": kind, "severity": severity, "score": 1.0,
            "field": first["field_name"], "claim_a_id": first.get("claim_id"),
            "claim_b_id": second.get("claim_id") if second else None,
            "evidence_ids": list(dict.fromkeys([first["evidence_id"]] + ([second["evidence_id"]] if second else []))),
            "values": [first["value"]] + ([second["value"]] if second else []), "rationale": rationale, "status": "open"})

    for field in ("amount", "payment_amount"):
        for first, second in combinations(by_field[field], 2):
            a, b = _number(first["value"]), _number(second["value"])
            if a is not None and b is not None and abs(a - b) > tolerance:
                add("NUMERIC", "high", first, second, f"Conflicting {field} values exceed tolerance {tolerance}.")
    for first in by_field["amount"]:
        for second in by_field["payment_amount"]:
            a, b = _number(first["value"]), _number(second["value"])
            if a is not None and b is not None and abs(a - b) > tolerance:
                add("NUMERIC", "high", first, second, "Invoice amount differs from payment amount.")
    for field in ("invoice_id", "vendor", "date", "payment_status"):
        for first, second in combinations(by_field[field], 2):
            if str(first["value"]).strip().casefold() == str(second["value"]).strip().casefold():
                continue
            kind = "TEMPORAL" if field == "date" else "SEMANTIC"
            if field == "date":
                try:
                    date.fromisoformat(str(first["value"])); date.fromisoformat(str(second["value"]))
                except ValueError:
                    continue
            add(kind, "high" if field in {"invoice_id", "payment_status"} else "medium", first, second, f"Conflicting {field} claims for this case.")
    for prior in prior_invoices or []:
        for current in by_field["invoice_id"]:
            same_vendor = any(str(v["value"]).strip().casefold() == str(prior["vendor"]).strip().casefold() for v in by_field["vendor"])
            if same_vendor and str(current["value"]).strip().casefold() == str(prior["invoice_id"]).strip().casefold():
                add("DUPLICATE", "high", current, None, f"Invoice ID also occurs in prior case {prior['case_id']}.")
                findings[-1]["related_case_id"] = prior["case_id"]
    return findings
