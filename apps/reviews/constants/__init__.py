from apps.bookings.choices import BookingStatus

MIN_RATING = 1
MAX_RATING = 5
REVIEW_WINDOW_DAYS = 60
REVIEWABLE_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.COMPLETED)
