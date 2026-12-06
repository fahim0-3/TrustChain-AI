"""Regex-based extraction of normalized invoice and payment facts."""
import re
from typing import Any

from datetime import date, datetime

from .currency import CURRENCY_PATTERN, normalize_currency, parse_amount


INVOICE_ID_PATTERN = re.compile(
    r"(?<!\w)(?:invoice|inv(?:\.|\b)|bill|facture|رقم[ \t]*[.:]?[ \t]*الفاتورة|فاتورة)[ \t]*(?:(?:id|no\.?|number|n[ \t]*[°º]|رقم|#)[ \t]*(?:[:#=°º][ \t]*|\s+)|[:#=°º][ \t]*)(?=[A-Z0-9.-]*\d)([A-Z0-9][A-Z0-9.-]{2,})\b",
    re.I,
)
DATE_PATTERN = re.compile(
    r"(?im)^[ \t]*(?:invoice[ \t]+date|issue[ \t]+date|date[ \t]+of[ \t]+(?:issue|invoice)|date[ \t]+de[ \t]+facture|date[ \t]+d[\'’]?(?:émission|emission)|تاريخ(?:[ \t]+الفاتورة)?(?![ \t]+الاستحقاق)|issued|date)"
    r"[ \t]*[:=#;]?[ \t]*(?:\r?\n[ \t]*)?(?P<value>[^\r\n]{1,60})[ \t]*$"
)
DATE_VALUE_PATTERN = re.compile(
    r"(?<!\d)(?:\d{4}[/-]\d{1,2}[/-]\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2},?\s+\d{4}|"
    r"\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|janvier|janv|février|févr|fevrier|fevr|mars|avril|avr|mai|juin|juillet|juil|août|aout|septembre|sept|octobre|oct|novembre|nov|décembre|decembre|déc|dec|"
    r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?[,]?\s+\d{4})"
    r"(?!\d)",
    re.I,
)
AMOUNT_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_\u0600-\u06FF])(?P<label>grand[ \t]+total|total[ \t]+due|amount[ \t]+due|balance[ \t]+due|"
    rf"invoice[ \t]+total|payment(?:[ \t]+amount)?|paid|invoice[ \t]+amount|"
    rf"claim[ \t]+amount|montant(?:[ \t]+(?:total|à[ \t]+payer|a[ \t]+payer))?|"
    rf"total(?:[ \t]+(?:amount|due|ttc|tic|à[ \t]+payer|a[ \t]+payer))?|الإجمالي(?:[ \t]+النهائي)?|المجموع|amount)"
    rf"(?![A-Za-z0-9_\u0600-\u06FF])"
    rf"[ \t]*[:=]?[ \t]*(?P<currency_before>{CURRENCY_PATTERN})?[ \t]*"
    rf"(?P<value>\d[\d,.٫٬ \t\u00a0\u202f]*)(?![\d,.٫٬])"
    rf"(?:[ \t]*(?P<currency_after>{CURRENCY_PATTERN}))?",
    re.I,
)
VENDOR_LABEL_PATTERN = re.compile(r"(?:vendor|supplier|fournisseur|vendeur|البائع|المورد)\s*[:=]\s*([^\r\n,;]{2,80})", re.I)
BUYER_HEADING_PATTERN = re.compile(r"^\s*(?:bill(?:ed)?\s+to|sold\s+to|customer|client|acheteur|المشتري|العميل)\b", re.I)
HEADER_METADATA_PATTERN = re.compile(
    r"^\s*(?:a fictional company|seller\b|supplier\b|customer\b|n[°º]\s*(?:tva|[:#])|tax\s+no\.?|invoice\s+(?:no\.?|number|id|date)|"
    r"date\b|due\b|issued\b|devise\b|po\s+number|terms\b|accounts?@|www\.)",
    re.I,
)
HEADER_ADDRESS_PATTERN = re.compile(r"^\s*\d|\b(?:street|st\.|road|rd\.|avenue|ave\.|parkway|pkwy)\b", re.I)
INVOICE_WORD_PATTERN = re.compile(r"\bI\s*N\s*V\s*O\s*I\s*C\s*E\b|\bF\s*A\s*C\s*T\s*U\s*R\s*E\b|الفاتورة?", re.I)
HEADER_TRAILING_METADATA_PATTERN = re.compile(
    r"\b(?:date(?:\s+of\s+(?:issue|invoice)|\s+de\s+facture|\s+d[\'’]?(?:émission|emission))?|due\s+date|échéance|client|bill(?:ed)?\s+to|sold\s+to|"
    r"customer|vat\s+(?:no\.?|number)|tax\s+(?:no\.?|number)|po\s+number|تاريخ|العميل|المشتري)\b",
    re.I,
)
VENDOR_SUFFIX_PATTERN = re.compile(
    r"\b(?:private\s+limited|pvt\.?\s+Ltd\.?|limited|ltd\.?|incorporated|inc\.?|ine\.?|"
    r"corporation|corp\.?|llc|llp|gmbh|co\.?)(?=$|[^a-z])",
    re.I,
)


def _date_value(value: str, day_first: bool = False) -> str | None:
    value = value.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    value = value.strip().rstrip(".,")
    formats = ("%Y-%m-%d", "%Y/%m/%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y",
               "%B %d %Y", "%b %d %Y", "%d %B, %Y", "%d %b, %Y")
    candidates = [value]
    candidates.extend(match.group(0).rstrip(".,") for match in DATE_VALUE_PATTERN.finditer(value))
    french_months = {
        "janvier": 1, "janv": 1, "février": 2, "févr": 2, "fevrier": 2, "fevr": 2,
        "mars": 3, "avril": 4, "avr": 4, "mai": 5, "juin": 6, "juillet": 7, "juil": 7,
        "août": 8, "aout": 8, "septembre": 9, "sept": 9, "octobre": 10, "oct": 10,
        "novembre": 11, "nov": 11, "décembre": 12, "decembre": 12, "déc": 12, "dec": 12,
    }
    for candidate in dict.fromkeys(candidates):
        french_date = re.fullmatch(r"(\d{1,2})\s+([\wéûôêàèùç.]+),?\s+(\d{4})", candidate, re.I)
        if french_date:
            day, month_name, year = french_date.groups()
            month = french_months.get(month_name.casefold().rstrip("."))
            if month:
                try:
                    return date(int(year), month, int(day)).isoformat()
                except ValueError:
                    pass
        for date_format in formats:
            try:
                return datetime.strptime(candidate, date_format).date().isoformat()
            except ValueError:
                continue

        numeric = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", candidate)
        if not numeric:
            continue
        first, second, year = (int(part) for part in numeric.groups())
        if first > 12 >= second:
            day, month = first, second
        elif second > 12 >= first:
            month, day = first, second
        elif first == second:
            day = month = first
        elif day_first:
            day, month = first, second
        else:
            # Ambiguous dates need locale information; do not silently guess.
            continue
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            continue
    return None


def _header_vendor(text: str) -> tuple[str, int, int] | None:
    fallback = None
    for line_match in re.finditer(r"(?m)^[^\r\n]+", text):
        line = line_match.group(0)
        if BUYER_HEADING_PATTERN.match(line):
            return fallback
        if DATE_PATTERN.match(line) or (INVOICE_ID_PATTERN.search(line)
                                        and not VENDOR_SUFFIX_PATTERN.search(line)):
            return fallback
        candidate = re.sub(r"\b(?:tax\s+|commercial\s+)invoice\b", "", line, flags=re.I)
        # OCR may split the invoice heading; exclude it and following date,
        # tax, or buyer columns before treating text as a company name.
        candidate = INVOICE_WORD_PATTERN.split(candidate, maxsplit=1)[0]
        metadata = HEADER_TRAILING_METADATA_PATTERN.search(candidate)
        if metadata:
            candidate = candidate[:metadata.start()]
        candidate = candidate.strip(" \t-:|;,")
        if (not candidate or HEADER_METADATA_PATTERN.search(candidate)
                or (line.rstrip().endswith(":") and not line.lstrip().startswith(":"))
                or not candidate[0].isalpha()):
            continue
        suffix = VENDOR_SUFFIX_PATTERN.search(candidate)
        if suffix:
            value = candidate[:suffix.end()].strip(" \t-:|")
            if len(value) >= 2 and not re.match(r"^\d", value):
                start = line_match.start() + len(line) - len(line.lstrip())
                end = start + len(value)
                return value, start, end
        value = candidate.rstrip(" ")
        if not re.search(r"\bS\.A\.(?:S\.)?$", value, re.I):
            value = value.rstrip(".")
        if HEADER_ADDRESS_PATTERN.search(value):
            return fallback
        if (fallback and value.casefold().startswith(fallback[0].casefold() + " ")
                and len(value) <= 80 and any(character.isalpha() for character in value)):
            # OCR layouts sometimes print a short brand heading above the full supplier name.
            start = line_match.start() + len(line) - len(line.lstrip())
            fallback = (value, start, start + len(value))
        elif fallback is None and len(value) <= 80 and any(character.isalpha() for character in value):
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
        invoice_id = re.sub(r"^(INV|FA)\.(?=\d)", r"\1-", match.group(1), flags=re.I)
        claims.append({"evidence_id": eid, "field_name": "invoice_id", "value": invoice_id,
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
        normalized_date = _date_value(match.group("value"), day_first=bool(re.search(r"\bfacture\b", text, re.I)))
        if normalized_date is None:
            continue
        claims.append({"evidence_id": eid, "field_name": "date", "value": normalized_date,
                       "currency": None, "document_id": eid, "page": page,
                       "char_start": match.start(), "char_end": match.end(),
                       "text_span": text[max(0, match.start()-50):match.end()+50],
                       "extraction_confidence": .72, "entity_key": filename})

    for match in AMOUNT_PATTERN.finditer(text):
        prefix = text[max(0, match.start()-16):match.start()]
        if re.search(r"(?:sub\s+|net\s+|line\s+)$", prefix, re.I):
            continue
        currency_before = normalize_currency(match.group("currency_before"))
        currency_after = normalize_currency(match.group("currency_after"))
        currency = currency_before or currency_after
        if currency_before and currency_after and currency_before != currency_after:
            currency = None
        try:
            amount, _ = parse_amount(match.group("value"), currency)
        except ValueError:
            continue
        label = match.group("label").casefold()
        field = "payment_amount" if label.startswith(("payment", "paid")) else "amount"
        claims.append({"evidence_id": eid, "field_name": field, "value": format(amount, "f"),
                       "currency": currency, "document_id": eid, "page": page,
                       "char_start": match.start(), "char_end": match.end(),
                       "text_span": text[max(0, match.start()-50):match.end()+50],
                       "extraction_confidence": .72, "entity_key": filename})

    # Sparse Arabic OCR can put the label after its value or split them across lines.
    if re.search(r"(?:[رز]قم\s*\.?\s*[الفغ]اتورة|المجموع\s+ال[جخ]مل[يى])", text):
        def add_nearby(field: str, value: str, start: int, end: int, currency: str | None = None) -> None:
            claims.append({"evidence_id": eid, "field_name": field, "value": value,
                           "currency": currency, "document_id": eid, "page": page,
                           "char_start": start, "char_end": end,
                           "text_span": text[max(0, start-50):min(len(text), end+50)],
                           "extraction_confidence": .72, "entity_key": filename})

        if not any(claim["field_name"] == "invoice_id" for claim in claims):
            marker = re.search(r"[رز]قم\s*\.?\s*(?:الفاتورة|الغاتورة)", text)
            if marker:
                nearby = text[max(0, marker.start()-100):marker.end()+100]
                ids = list(re.finditer(r"(?<![\w/])(?:F(?:A)?|INV)[-\d]{4,}(?!\w)", nearby, re.I))
                if ids:
                    choice = min(ids, key=lambda item: abs(item.start() - (marker.end()-max(0, marker.start()-100))))
                    start = max(0, marker.start()-100) + choice.start()
                    add_nearby("invoice_id", choice.group(), start, start + len(choice.group()))

        if not any(claim["field_name"] == "date" for claim in claims):
            marker = re.search(r"(?<!استحقاق)(?:التاريخ|تاريخ\s+الفاتورة)(?!\s+الاستحقاق)", text)
            if marker:
                start_window = max(0, marker.start()-60)
                nearby = text[start_window:marker.end()+60]
                dates = list(DATE_VALUE_PATTERN.finditer(nearby))
                if dates:
                    due_marker = re.search(r"تاريخ\s+الاستحقاق", nearby)
                    following = [item for item in dates if item.start() >= marker.end()-start_window
                                 and (not due_marker or item.start() < due_marker.start())]
                    choice = following[0] if following else dates[0]
                    # shortcut: Arabic invoices here use day/month/year; a mixed-locale source needs explicit locale metadata.
                    value = _date_value(choice.group(), day_first=True)
                    if value:
                        start = start_window + choice.start()
                        add_nearby("date", value, start, start + len(choice.group()))

        if not any(claim["field_name"] == "amount" for claim in claims):
            markers = list(re.finditer(r"المجموع\s+ال[جخ]مل[يى]", text))
            if markers:
                marker = markers[-1]
                start_window = marker.end()
                nearby = text[start_window:start_window+700]
                money_pattern = r"(?<![\d.,])\d[\d .,  ]*[ \t]+(?P<currency>TND|MAD)\b"
                values = list(re.finditer(money_pattern, nearby, re.I))
                # A number after the total label without a readable currency is unresolved;
                # the preceding value may be VAT, so do not substitute it.
                if not values and not re.search(r"\d[\d ,.]*", nearby[:80]):
                    start_window = max(0, marker.start()-85)
                    nearby = text[start_window:marker.start()]
                    values = list(re.finditer(money_pattern, nearby, re.I))
                if values:
                    choice = values[-1]
                    currency = normalize_currency(choice.group("currency"))
                    try:
                        amount, _ = parse_amount(choice.group()[:-len(choice.group("currency"))], currency)
                    except ValueError:
                        pass
                    else:
                        start = start_window + choice.start()
                        add_nearby("amount", format(amount, "f"), start, start_window + choice.end(), currency)
    return claims
