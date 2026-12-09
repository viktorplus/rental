"""Rules of the bookings app: numbers used in model checks and database constraints, and status sets."""

from apps.bookings.choices import BookingStatus

MAX_NIGHTS = 30
MAX_DAYS_AHEAD = 365
# A landlord answers a request within this many hours of its creation and before its check-in day; after that
# the request expires: it frees the dates and the tenant's limit, the tenant gets a mail.
REQUEST_ANSWER_HOURS = 24
# The landlord sees the name of the tenant once the booking is confirmed: they meet the guest at check-in.
TENANT_NAME_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.COMPLETED)
# A tenant may have at most this many requests waiting for the landlord's answer; the next one is 409.
MAX_PENDING_BOOKINGS = 3
# Statuses that do not hold the dates: such a booking will not take place.
FREE_STATUSES = (BookingStatus.REJECTED, BookingStatus.CANCELLED, BookingStatus.EXPIRED)
# A tenant cancels at the latest this many days before check-in; a landlord cancels until the check-in day.
CANCELLATION_DEADLINE_DAYS = 1
