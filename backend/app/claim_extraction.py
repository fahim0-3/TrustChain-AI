"""Regex-based extraction of normalized invoice and payment facts."""
import re
from typing import Any

from .currency import normalize_currency, parse_amount


def extract(text: str, eid: str, filename: str, page: int = 1) -> list[dict[str, Any]]:
    # Match a complete invoice ID; do not match "Inv" inside "Invoice".
    patterns = {
        "invoice_id": r"\b(?:invoice|inv)(?:\s*(?:id|no|number|#))?\s*[:#=]\s*([A-Z0-9-]{3,})",
        "vendor": r"(?:vendor|supplier)\s*[:=]\s*([^\r\n,;]{2,80})",
        "category": r"category\s*[:=]\s*([^\r\n,;]{2,60})",
        "date": r"date\s*[:=]\s*(\d{4}-\d{2}-\d{2})",
    }
    claims = []
    amount_pattern = r"\b(?P<label>payment(?:\s+amount)?|paid|total(?:\s+amount)?|claim(?:\s+amount)?|amount)\b\s*[:=]?\s*(?P<currency_before>INR|₹|Rs\.?|USD|\$|EUR|€|GBP|£)?\s*(?P<value>\d[\d,]*(?:\.\d{1,2})?)(?:\s*(?P<currency_after>INR|₹|Rs\.?|USD|\$|EUR|€|GBP|£))?"
    patterns["payment_status"] = r"\bpayment\s+status\s*[:=]\s*(paid|unpaid|pending)\b"
    patterns["manager_approval"] = r"\bmanager\s+approval\s*[:=]\s*(yes|no|approved|denied)\b"
    for field, pattern in patterns.items():
        for match in re.finditer(pattern, text, re.I):
            value: Any = match.group(1).strip()
            if field == "manager_approval":
                value = value.lower() in {"yes", "approved"}
            claims.append({"evidence_id": eid, "field_name": field, "value": value, "currency": None,
                           "document_id": eid, "page": page, "char_start": match.start(),
                           "char_end": match.end(), "text_span": text[max(0, match.start()-50):match.end()+50],
                           "extraction_confidence": .72, "entity_key": filename})
    for match in re.finditer(amount_pattern, text, re.I):
        try:
            amount, _ = parse_amount(match.group("value"))
        except ValueError:
            continue
        currency_before = normalize_currency(match.group("currency_before"))
        currency_after = normalize_currency(match.group("currency_after"))
        currency = currency_before or currency_after
        if currency_before and currency_after and currency_before != currency_after:
            currency = None
        label = match.group("label").casefold()
        field = "payment_amount" if label.startswith(("payment", "paid")) else "amount"
        claims.append({"evidence_id": eid, "field_name": field, "value": format(amount, "f"),
                       "currency": currency, "document_id": eid, "page": page,
                       "char_start": match.start(), "char_end": match.end(),
                       "text_span": text[max(0, match.start()-50):match.end()+50],
                       "extraction_confidence": .72, "entity_key": filename})
    return claims
