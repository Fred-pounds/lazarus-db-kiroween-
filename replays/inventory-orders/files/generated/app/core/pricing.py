from decimal import Decimal, ROUND_HALF_UP


def get_discount_tier(quantity):
    """
    Returns discount percentage as an integer based on quantity.
    Tier boundaries: 0-9 -> 0%, 10-24 -> 5%, 25-49 -> 10%, 50-99 -> 15%, 100+ -> 20%
    """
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
    """
    Calculate discounted total using INTEGER DIVISION (Python 2 semantics).
    This is a critical business rule: the discount is computed using integer
    arithmetic to avoid floating-point inconsistencies in legacy billing.

    Returns (discount_pct, total_amount) tuple.
    """
    discount_pct = get_discount_tier(quantity)

    # Convert unit_price to integer cents to use integer arithmetic
    unit_price_cents = int(unit_price * 100)

    # Python 2 integer division (flooring division in Python 3 //)
    discount_cents = (unit_price_cents * discount_pct) // 100

    discounted_price_cents = unit_price_cents - discount_cents
    total_cents = discounted_price_cents * quantity

    # Convert back to currency using Python 2 integer division
    total = total_cents // 100

    return discount_pct, total


def round_currency(amount):
    """
    Round to 2 decimal places using round-half-away-from-zero
    (Python 2 round() behavior, whereas Python 3 uses banker's rounding).
    """
    if isinstance(amount, float):
        # Convert float to string representation to avoid precision issues
        d = Decimal(str(amount))
    else:
        d = Decimal(amount)
    
    rounded = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    
    # If the input was float, return float to preserve exact legacy return type,
    # or match the type of the amount.
    if isinstance(amount, float):
        return float(rounded)
    elif isinstance(amount, int):
        return float(rounded)  # Or keep as float/Decimal depending on legacy. Legacy round() returns float.
    return float(rounded)
