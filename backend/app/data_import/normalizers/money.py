"""Exact INR conversions into whole paise. No floating point is ever used for money."""

from decimal import Decimal, InvalidOperation

PAISE_PER_RUPEE = 100
PAISE_PER_LAKH = 100_000 * PAISE_PER_RUPEE  # 10,000,000
PAISE_PER_CRORE = 100 * PAISE_PER_LAKH  # 1,000,000,000


class MoneyError(ValueError):
    pass


def _to_paise(text: str, factor: int) -> int:
    cleaned = text.strip().replace(",", "").replace("₹", "")
    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise MoneyError(f"Not a number: {text!r}") from exc
    if value < 0:
        raise MoneyError(f"Negative amount: {text!r}")
    paise = value * factor
    if paise != paise.to_integral_value():
        raise MoneyError(f"Amount {text!r} does not convert to whole paise")
    return int(paise)


def lakh_to_paise(text: str | int) -> int:
    return _to_paise(str(text), PAISE_PER_LAKH)


def crore_to_paise(text: str | int) -> int:
    return _to_paise(str(text), PAISE_PER_CRORE)


def parse_crore_display(text: str) -> int:
    """'₹25.2 Cr' -> paise."""
    cleaned = text.replace("₹", "").replace("Cr", "").strip()
    return crore_to_paise(cleaned)


def paise_to_crore_text(paise: int) -> str:
    """Exact decimal crore string for CSV output (for example 250000000 -> '0.25')."""
    value = Decimal(paise) / PAISE_PER_CRORE
    text = format(value.normalize(), "f")
    return text
