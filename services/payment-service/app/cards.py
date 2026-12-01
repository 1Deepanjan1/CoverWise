"""Simulated card processing. Only published test card numbers are accepted; no real gateway."""

from datetime import date

from coverwise_common.errors import ApiError

# number -> (brand, approved?)
TEST_CARDS = {
    "4111111111111111": ("VISA", True),
    "5555555555554444": ("MASTERCARD", True),
    "4000000000000002": ("VISA", False),  # always declined
}


def luhn_ok(number: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def check_card(number: str, expiry: str) -> tuple[str, bool, str]:
    """Return (brand, approved, last4). Raises ApiError for invalid / non-test cards."""
    digits = number.replace(" ", "").replace("-", "")
    if not digits.isdigit() or not 12 <= len(digits) <= 19 or not luhn_ok(digits):
        raise ApiError(422, "Card number is invalid", "VALIDATION_ERROR")
    month, year = int(expiry[:2]), 2000 + int(expiry[3:])
    today = date.today()
    if (year, month) < (today.year, today.month):
        raise ApiError(422, "Card has expired", "VALIDATION_ERROR")
    if digits not in TEST_CARDS:
        raise ApiError(
            400, "Simulated payments accept test cards only (e.g. 4111 1111 1111 1111)", "TEST_CARD_REQUIRED"
        )
    brand, approved = TEST_CARDS[digits]
    return brand, approved, digits[-4:]
