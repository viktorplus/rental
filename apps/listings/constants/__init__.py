"""Rule numbers of the listings app: they are used both in model fields and in database constraints."""

from decimal import Decimal

POSTAL_CODE_LENGTH = 5
POSTAL_CODE_REGEX = r"^\d{5}$"

DESCRIPTION_MAX_LENGTH = 5000

MIN_PRICE = Decimal("0.01")
MIN_ROOMS = 1
MAX_ROOMS = 20

MIN_GUESTS = 1
MAX_GUESTS = 20
DEFAULT_MAX_GUESTS = 2
