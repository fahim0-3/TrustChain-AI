"""Conservative currency parsing for policy comparisons (no implicit FX rates)."""
import re
from decimal import Decimal, InvalidOperation

ALIASES = {
    "₹": "INR", "rs": "INR", "rs.": "INR", "inr": "INR",
    "$": "USD", "usd": "USD", "€": "EUR", "eur": "EUR",
    "£": "GBP", "gbp": "GBP", "a$": "AUD", "au$": "AUD",
    "ca$": "CAD", "c$": "CAD",
}
CURRENCY_PATTERN = r"(?:AU\$|A\$|CA\$|C\$|AUD|CAD|INR|USD|EUR|GBP|Rs\.?|₹|\$|€|£)"


def normalize_currency(value: str | None) -> str | None:
    if not value:
        return None
    key = value.strip().casefold()
    return ALIASES.get(key, key.upper() if re.fullmatch(r"[a-zA-Z]{3}", key) else None)


def parse_amount(value: str) -> tuple[Decimal, str | None]:
    match = re.fullmatch(rf"\s*({CURRENCY_PATTERN})?\s*([\d,]+(?:\.\d{{1,2}})?)\s*", value, re.I)
    if not match:
        raise ValueError("Amount must include a number and optional supported currency")
    try:
        amount = Decimal(match.group(2).replace(",", ""))
    except InvalidOperation as error:
        raise ValueError("Invalid amount") from error
    return amount, normalize_currency(match.group(1))
