"""Regex-based extraction of normalized invoice and payment facts."""
import re
from typing import Any

from datetime import date, datetime

from .currency import CURRENCY_PATTERN, normalize_currency, parse_amount


INVOICE_ID_PATTERN = re.compile(
    r"\b(?:invoice|inv|bill)\b[ \t]*(?:(?:id|no\.?|number|#)[ \t]*(?:[:#=][ \t]*|\s+)|[:#=][ \t]*)(?=[A-Z0-9-]*\d)([A-Z0-9][A-Z0-9-]{2,})\b",
    re.I,
)
DATE_PATTERN = re.compile(
    r"(?im)^[ \t]*(?:invoice[ \t]+date|date[ \t]+of[ \t]+(?:issue|invoice)|issued|date)"
    r"[ \t]*[:=#]?[ \t]*(?:\r?\n[ \t]*)?(?P<value>[^\r\n]{1,40})[ \t]*$"
)
AMOUNT_PATTERN = re.compile(
    rf"\b(?P<label>grand[ \t]+total|total[ \t]+due|amount[ \t]+due|balance[ \t]+due|"
    rf"invoice[ \t]+total|payment(?:[ \t]+amount)?|paid|invoice[ \t]+amount|"
    rf"claim[ \t]+amount|total(?:[ \t]+amount)?|amount)\b"
    rf"[ \t]*[:=]?[ \t]*(?P<currency_before>{CURRENCY_PATTERN})?[ \t]*"
    rf"(?P<value>\d[\d,]*(?:\.\d{{1,2}})?)(?![\d,]|\.\d)"
    rf"(?:[ \t]*(?P<currency_after>{CURRENCY_PATTERN}))?",
    re.I,
)
VENDOR_LABEL_PATTERN = re.compile(r"(?:vendor|supplier)\s*[:=]\s*([^\r\n,;]{2,80})", re.I)
BUYER_HEADING_PATTERN = re.compile(r"^\s*(?:bill(?:ed)?\s+to|sold\s+to|customer)\b", re.I)
HEADER_METADATA_PATTERN = re.compile(
    r"^\s*(?:a fictional company|tax\s+no\.?|invoice\s+(?:no\.?|number|id|date)|"
    r"date\b|due\b|issued\b|po\s+number|terms\b|accounts?@|www\.)",
    re.I,
)
HEADER_ADDRESS_PATTERN = re.compile(r"^\s*\d|\b(?:street|st\.|road|rd\.|avenue|ave\.|parkway|pkwy)\b", re.I)
VENDOR_SUFFIX_PATTERN = re.compile(
    r"\b(?:private\s+limited|pvt\.?\s+Ltd\.?|limited|ltd\.?|incorporated|inc\.?|"
    r"corporation|corp\.?|llc|llp|gmbh|co\.?)(?=$|[^a-z])",
    re.I,
)


def _date_value(value: str) -> str | None:
    value = value.strip().rstrip(".,")
    formats = ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y",
               "%B %d %Y", "%b %d %Y", "%d %B, %Y", "%d %b, %Y")
    for date_format in formats:
        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            continue

    numeric = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", value)
    if not numeric:
        return None
    first, second, year = (int(part) for part in numeric.groups())
    if first > 12 >= second:
        day, month = first, second
    elif second > 12 >= first:
        month, day = first, second
    elif first == second:
        day = month = first
    else:
        # Ambiguous dates need locale information; do not silently guess.
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _header_vendor(text: str) -> tuple[str, int, int] | None:
    fallback = None
    for line_match in re.finditer(r"(?m)^[^\r\n]+", text):
        line = line_match.group(0)
        if BUYER_HEADING_PATTERN.match(line):
            return fallback
        candidate = re.sub(r"\b(?:tax\s+|commercial\s+)?invoice\b", "", line, flags=re.I)
        suffix = VENDOR_SUFFIX_PATTERN.search(candidate)
        if suffix:
            value = candidate[:suffix.end()].strip(" \t-:|")
            if len(value) >= 2 and not re.match(r"^\d", value):
                start = line_match.start() + len(line) - len(line.lstrip())
                end = start + len(value)
                return value, start, end
        value = candidate.strip(" \t-:|")
        if not value or HEADER_METADATA_PATTERN.search(value):
            continue
        if HEADER_ADDRESS_PATTERN.search(value):
            return fallback
        if fallback is None and len(value) <= 80 and re.search(r"[A-Za-z]", value):
            start = line_match.start() + len(line) - len(line.lstrip())
            fallback = (value, start, start + len(value))
    return fallback


def extract(text: str, eid: str, filename: str, page: int = 1) -> list[dict[str, Any]]:
    patterns = {
        "category": r"category\s*[:=]\s*([^\r\n,;]{2,60})",
        "payment_status": r"\bpayment\s+status\s*[:=]\s*(paid|unpaid|pending)\b",
        "manager_approval": r"\bmanager\s+approval\s*[:=]\s*(yes|no|approved|denied)\b",
    }
    claims = []
    for field, pattern in patterns.items():
        for match in re.finditer(pattern, text, re.I):
            value: Any = match.group(1).strip()
            if field == "manager_approval":
                value = value.lower() in {"yes", "approved"}
            claims.append({"evidence_id": eid, "field_name": field, "value": value, "currency": None,
                           "document_id": eid, "page": page, "char_start": match.start(),
                           "char_end": match.end(), "text_span": text[max(0, match.start()-50):match.end()+50],
                           "extraction_confidence": .72, "entity_key": filename})

    for match in INVOICE_ID_PATTERN.finditer(text):
        claims.append({"evidence_id": eid, "field_name": "invoice_id", "value": match.group(1),
                       "currency": None, "document_id": eid, "page": page,
                       "char_start": match.start(), "char_end": match.end(),
                       "text_span": text[max(0, match.start()-50):match.end()+50],
                       "extraction_confidence": .72, "entity_key": filename})

    for match in VENDOR_LABEL_PATTERN.finditer(text):
        claims.append({"evidence_id": eid, "field_name": "vendor", "value": match.group(1).strip(),
                       "currency": None, "document_id": eid, "page": page,
                       "char_start": match.start(), "char_end": match.end(),
                       "text_span": text[max(0, match.start()-50):match.end()+50],
                       "extraction_confidence": .72, "entity_key": filename})
    if not any(claim["field_name"] == "vendor" for claim in claims):
        header_vendor = _header_vendor(text)
        if header_vendor:
            value, start, end = header_vendor
            claims.append({"evidence_id": eid, "field_name": "vendor", "value": value,
                           "currency": None, "document_id": eid, "page": page,
                           "char_start": start, "char_end": end,
                           "text_span": text[max(0, start-50):end+50],
                           "extraction_confidence": .72, "entity_key": filename})

    for match in DATE_PATTERN.finditer(text):
        normalized_date = _date_value(match.group("value"))
        if normalized_date is None:
            continue
        claims.append({"evidence_id": eid, "field_name": "date", "value": normalized_date,
                       "currency": None, "document_id": eid, "page": page,
                       "char_start": match.start(), "char_end": match.end(),
                       "text_span": text[max(0, match.start()-50):match.end()+50],
                       "extraction_confidence": .72, "entity_key": filename})

    for match in AMOUNT_PATTERN.finditer(text):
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
