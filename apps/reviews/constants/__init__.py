"""Rule numbers of the reviews app: rating, comment limit and the window for leaving a review."""

from apps.bookings.choices import BookingStatus

MIN_RATING = 1
MAX_RATING = 5
COMMENT_MAX_LENGTH = 2000
REVIEW_WINDOW_DAYS = 60
# A review can be left only about a stay that took place (a confirmed or completed booking).
REVIEWABLE_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.COMPLETED)

# AI rating of the pair "full address + owner" by its reviews: a score from MIN_AI_SCORE to MAX_AI_SCORE with one
# decimal and a short summary in every language.
MIN_AI_SCORE = 0
MAX_AI_SCORE = 10
AI_SUMMARY_MAX_LENGTH = 300
# How many last months, the current one included, the request counts the reviews of.
AI_FREQUENCY_MONTHS = 12
