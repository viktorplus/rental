"""Rule numbers of the listings app: they are used both in model fields and in database constraints."""

from decimal import Decimal

POSTAL_CODE_LENGTH = 5
POSTAL_CODE_REGEX = r"^[0-9]{5}$"

TITLE_MAX_LENGTH = 200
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
# The most pixels of a picture. A decoded pixel takes 3-4 bytes of memory whatever the size of the file.
MAX_PHOTO_PIXELS = 25_000_000
# The suffix of a stored file by its Pillow format: the name of the sent file does not count.
PHOTO_SUFFIXES = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
PHOTO_FORMATS = tuple(PHOTO_SUFFIXES)

# Coordinates of an address in degrees, from Nominatim (OpenStreetMap); about ten centimetres at this precision.
COORDINATE_DECIMAL_PLACES = 6
MAX_LATITUDE = 90
MAX_LONGITUDE = 180
# The parts of an address the coordinates depend on: a change of one of them looks the coordinates up again.
GEOCODED_ADDRESS_FIELDS = ("street", "house_number", "postal_code", "city")
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
# The addresses of the project are German (lands, five-digit postal codes): the search stays in Germany.
NOMINATIM_COUNTRY_CODE = "de"
# The usage policy of Nominatim: not more than one request a second.
GEOCODE_INTERVAL_SECONDS = 1
GEOCODE_TIMEOUT_SECONDS = 5
# The most of an answer that is read: one search result is about a kilobyte, a longer body is not an answer.
GEOCODE_MAX_ANSWER_BYTES = 64 * 1024
