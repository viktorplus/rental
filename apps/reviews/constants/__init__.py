"""Rule numbers of the reviews app: rating, comment limit and the window for leaving a review."""

from apps.bookings.choices import BookingStatus

MIN_RATING = 1
MAX_RATING = 5
COMMENT_MAX_LENGTH = 2000
REVIEW_WINDOW_DAYS = 60
# A review can be left only about a stay that took place (a confirmed or completed booking).
REVIEWABLE_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.COMPLETED)
