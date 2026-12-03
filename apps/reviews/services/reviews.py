"""The review service."""

import logging
import statistics
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.bookings.errors import BookingNotFoundError, NotYourBookingError
from apps.bookings.repositories import BookingRepository
from apps.common.errors import DomainError
from apps.listings.models import Listing
from apps.reviews.constants import MAX_RATING, MIN_RATING
from apps.reviews.errors import (
    ReviewDeleteNotAllowedError,
    ReviewEditNotAllowedError,
    ReviewExistsError,
    ReviewNotAllowedError,
    ReviewNotFoundError,
    ReviewRemovedError,
    ReviewWindowClosedError,
)
from apps.reviews.models import Review, review_window_closed
from apps.reviews.repositories import ReviewRepository
from apps.users.models import User

logger = logging.getLogger(__name__)

# The unique index that two reviews of one booking sent at the same moment run into.
LIVE_REVIEW_CONSTRAINT = "unique_live_review_booking"
# The model rules whose error is a conflict with the state of the booking, not wrong input: 409 with this code.
CONFLICTS: dict[str, type[DomainError]] = {
    "review_not_allowed": ReviewNotAllowedError,
    "review_window_closed": ReviewWindowClosedError,
    "review_removed": ReviewRemovedError,
}


def summarize_ratings(ratings: list[int]) -> dict[str, Any]:
    """Return the median, the number of reviews per rating and their count; no ratings: median None."""
    # The median and not the average: 5, 5, 5, 1, 1 is 5 - most guests were happy; the average 3.4 says nobody.
    return {
        "median": statistics.median(ratings) if ratings else None,
        "distribution": {rating: ratings.count(rating) for rating in range(MIN_RATING, MAX_RATING + 1)},
        "count": len(ratings),
    }


class ReviewService:
    """Review rules: it returns data or raises an error from errors/, and knows nothing about HTTP.

    Every write goes through the service, which calls full_clean() before save().
    """

    def __init__(self, repository: ReviewRepository | None = None,
                 booking_repository: BookingRepository | None = None) -> None:
        # The repositories are passed in from outside: a test can substitute its own.
        self.repository = repository or ReviewRepository()
        self.booking_repository = booking_repository or BookingRepository()

    def get_review(self, review_id: UUID) -> Review:
        """Return the live review with this pk; otherwise ReviewNotFoundError."""
        review = self.repository.get(review_id)
        if review is None:
            raise ReviewNotFoundError()
        return review

    def create_review(self, user: User, data: dict[str, Any]) -> Review:
        """Create a review of the user's booking: unknown 404, another's 403, then the stay and the window (409)."""
        booking = self.booking_repository.get(data["booking"])
        if booking is None:
            raise BookingNotFoundError()
        # Whose booking it is comes before its state: a booking of another tenant gets 403 whatever its status.
        if booking.tenant_id != user.pk:
            raise NotYourBookingError()
        review = Review(**{**data, "booking": booking})
        self._check_rules(review)
        try:
            with transaction.atomic():
                if self.repository.live_exists(booking):
                    raise ReviewExistsError()
                # One live review per booking is left to the check above and to the database: its unique index
                # decides between two reviews that come at the same moment.
                self.repository.create(review)
        except IntegrityError as exc:
            if LIVE_REVIEW_CONSTRAINT in str(exc):
                raise ReviewExistsError() from exc
            raise
        logger.info("Review %s of booking %s created", review.pk, booking.pk)
        return review

    @staticmethod
    def _check_rules(review: Review) -> None:
        """Run the model rules of a new review; a rule broken by the state of the booking is a 409 with its code."""
        try:
            # Every constraint except those on the booking: one live review per booking is a 409 review_exists, decided
            # by the check under the transaction below and by the unique index; the booking itself is already loaded.
            review.full_clean(exclude={"booking"})
        except ValidationError as exc:
            for error in exc.error_dict.get("booking", []):
                if error.code in CONFLICTS:
                    raise CONFLICTS[error.code](error.messages[0]) from exc
            raise

    def edit_review(self, review: Review, data: dict[str, Any]) -> Review:
        """Save the new rating and comment once, within the window; edited_at marks the review as edited.

        Data without a field changes nothing and does not use up the edit.
        """
        with transaction.atomic():
            review = self._lock(review)
            self._check_window(review)
            if not review.can_edit():
                raise ReviewEditNotAllowedError()
            if not data:
                return review
            for field, value in data.items():
                setattr(review, field, value)
            review.edited_at = timezone.now()
            review.full_clean()
            self.repository.update(review, [*data, "edited_at", "updated_at"])
        logger.info("Review %s edited: %s", review.pk, ", ".join(data))
        return review

    def delete_review(self, review: Review) -> None:
        """Delete the review softly, once per booking, within the window."""
        with transaction.atomic():
            review = self._lock(review)
            self._check_window(review)
            if not review.can_delete():
                raise ReviewDeleteNotAllowedError()
            self.repository.soft_delete(review)
        logger.info("Review %s deleted", review.pk)

    def listing_reviews(self, listing: Listing) -> QuerySet[Review]:
        """Return the reviews of the pair "full address + owner" of the listing: earlier listings count too."""
        return self.repository.for_pair(listing.address_id, listing.owner_id)

    def rating_summary(self, listing: Listing) -> dict[str, Any]:
        """Return the median, the number of reviews per rating and their count; no reviews: median None."""
        return summarize_ratings(self.repository.ratings_for_pair(listing.address_id, listing.owner_id))

    def _lock(self, review: Review) -> Review:
        """Read the review again under the lock of its row: of two changes at one moment the second sees the first."""
        locked = self.repository.get_for_update(review.pk)
        if locked is None:
            raise ReviewNotFoundError()
        return locked

    def _check_window(self, review: Review) -> None:
        """Raise ReviewWindowClosedError when the review window of the stay is closed (review_window_closed())."""
        if review_window_closed(review.booking.end_date, timezone.localdate()):
            raise ReviewWindowClosedError()
