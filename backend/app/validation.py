"""Small input-validation helpers shared by route handlers."""
MAX_QUANTITY = 1_000_000


def clean_text(value, max_len=200):
    """Coerce any JSON value to a trimmed string of bounded length."""
    return str(value if value is not None else "").strip()[:max_len]


def parse_quantity(value):
    """Parse a positive whole quantity (1..MAX_QUANTITY) or return None.

    Rejects booleans, fractional numbers and non-numeric strings instead of
    raising (which would surface as a 500 error).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    try:
        qty = int(value)
    except (TypeError, ValueError):
        return None
    if qty < 1 or qty > MAX_QUANTITY:
        return None
    return qty
