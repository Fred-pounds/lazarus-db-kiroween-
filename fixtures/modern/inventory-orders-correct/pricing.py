"""Python 3 reference port of legacy pricing.py."""
from decimal import ROUND_HALF_UP, Decimal


def get_discount_tier(quantity):
    if quantity < 0:
        raise ValueError("Quantity cannot be negative")
    if quantity < 10:
        return 0
    elif quantity < 25:
        return 5
    elif quantity < 50:
        return 10
    elif quantity < 100:
        return 15
    else:
        return 20


def calculate_discount(quantity, unit_price):
    discount_pct = get_discount_tier(quantity)
    unit_price_cents = int(unit_price * 100)
    # Legacy Python 2 `/` on ints truncates toward negative infinity: use //.
    discount_cents = (unit_price_cents * discount_pct) // 100
    discounted_price_cents = unit_price_cents - discount_cents
    total_cents = discounted_price_cents * quantity
    total = total_cents // 100
    return discount_pct, total


def round_currency(amount):
    """Round half away from zero on the exact binary value (legacy round())."""
    return float(Decimal(amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
