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

    IMPORTANT: Uses / operator which in Python 2 performs integer division
    when both operands are integers. In Python 3, this would give a float.
    """
    discount_pct = get_discount_tier(quantity)

    # Convert unit_price to integer cents to use integer arithmetic
    unit_price_cents = int(unit_price * 100)

    # INTEGER DIVISION HERE: in Python 2, this truncates; in Python 3 it would not
    discount_cents = (unit_price_cents * discount_pct) / 100

    discounted_price_cents = unit_price_cents - discount_cents
    total_cents = discounted_price_cents * quantity

    # Convert back to currency
    total = total_cents / 100

    return discount_pct, total

def round_currency(amount):
    """
    Round to 2 decimal places using Python 2 round() which uses
    round-half-away-from-zero (differs from Python 3 banker's rounding).
    """
    return round(amount, 2)
