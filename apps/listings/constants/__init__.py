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

# Photos of a listing: the file size limit, how many photos one listing takes and the Pillow formats it accepts.
MAX_PHOTO_SIZE_MB = 5
MAX_PHOTO_SIZE = MAX_PHOTO_SIZE_MB * 1024 * 1024
# The whole upload request: the file plus room for the multipart boundaries and headers (64 KB).
MAX_PHOTO_REQUEST_SIZE = MAX_PHOTO_SIZE + 64 * 1024
MAX_PHOTOS = 10
# The suffix of a stored file by its Pillow format: the name of the sent file does not count.
PHOTO_SUFFIXES = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
PHOTO_FORMATS = tuple(PHOTO_SUFFIXES)
