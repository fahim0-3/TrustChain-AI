"""Conservative currency parsing for policy comparisons (no implicit FX rates)."""
import re
from decimal import Decimal, InvalidOperation

ALIASES = {
    "₹": "INR", "rs": "INR", "rs.": "INR", "inr": "INR",
    "$": "USD", "usd": "USD", "€": "EUR", "eur": "EUR",
    "£": "GBP", "gbp": "GBP", "tnd": "TND", "mad": "MAD", "a$": "AUD", "au$": "AUD",
    "ca$": "CAD", "c$": "CAD", "د.إ": "AED", "دإ": "AED",
    "ج.م": "EGP", "جم": "EGP", "ر.س": "SAR", "رس": "SAR",
    "ریال": "IRR",
}
CURRENCY_PATTERN = (
    r"(?:AU\$|A\$|CA\$|C\$|AED|EGP|IRR|SAR|AUD|CAD|INR|USD|EUR|GBP|TND|MAD|"
    r"د\.?\s*إ|ج\.?\s*م|ر\.?\s*س|ریال|ريال|Rs\.?|₹|\$|€|£)"
)


def normalize_currency(value: str | None) -> str | None:
    if not value:
        return None
    key = re.sub(r"[\s\u200e\u200f\u061c]", "", value.strip().casefold())
    return ALIASES.get(key, key.upper() if re.fullmatch(r"[a-zA-Z]{3}", key) else None)


def parse_amount(value: str, currency_hint: str | None = None) -> tuple[Decimal, str | None]:
    match = re.fullmatch(
        rf"\s*({CURRENCY_PATTERN})?\s*([\d][\d,.٫٬ \t\u00a0\u202f]*)\s*",
        value, re.I,
    )
    if not match:
        raise ValueError("Amount must include a number and optional supported currency")

    raw = match.group(2).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    raw = raw.replace("٬", ",").replace("٫", ".")
    grouped_space = bool(re.search(r"[ \t\u00a0\u202f]", raw))
    normalized = re.sub(r"[ \t\u00a0\u202f]", "", raw)
    currency = normalize_currency(match.group(1)) or normalize_currency(currency_hint)
    if "," in normalized and "." in normalized:
        if normalized.rfind(",") > normalized.rfind("."):
            normalized = normalized.replace(".", "").replace(",", ".")
        else:
            normalized = normalized.replace(",", "")
    elif "," in normalized:
        fraction = normalized.rsplit(",", 1)[1]
        if len(fraction) in {1, 2} or (
            len(fraction) == 3 and (grouped_space or currency in {"TND", "MAD"})
        ):
            normalized = normalized.replace(",", ".")
        else:
            normalized = normalized.replace(",", "")
    elif "." in normalized:
        fraction = normalized.rsplit(".", 1)[1]
        if normalized.count(".") > 1:
            normalized = normalized.replace(".", "")
        elif len(fraction) == 3 and currency not in {"TND", "MAD"}:
            raise ValueError("Three decimal places require a three-decimal currency")
    try:
        amount = Decimal(normalized)
    except InvalidOperation as error:
        raise ValueError("Invalid amount") from error
    if amount.as_tuple().exponent < -2 and currency not in {"TND", "MAD"}:
        raise ValueError("Three decimal places require a three-decimal currency")
    return amount, currency
