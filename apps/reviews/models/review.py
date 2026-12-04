"""Review of a booking."""

from collections.abc import Iterable
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.bookings.models import Booking, stay_is_over
from apps.common.models import BaseModel, SoftDeleteModel
from apps.reviews.constants import (
    COMMENT_MAX_LENGTH,
    MAX_RATING,
    MIN_RATING,
    REVIEW_WINDOW_DAYS,
    REVIEWABLE_STATUSES,
)


def review_window_closed(end_date: date, today: date) -> bool:
    """Tell whether the review window of a stay with this check-out day is closed today.

    The window lasts REVIEW_WINDOW_DAYS days after check-out; a new review and every later action check it here.
    """
    return today > end_date + timedelta(days=REVIEW_WINDOW_DAYS)


def new_review_error(booking: Booking, reviews: Iterable["Review"]) -> ValidationError | None:
    """Return why the booking takes no new review today, or None if it does; the code says which rule it is.

    The stay is over, the review window is open, no moderator has deleted a review of it and it has no live one. reviews
    are all reviews of the booking, deleted ones too: Review.clean() reads them, a list of bookings has them loaded.
    """
    today = timezone.localdate()
    if booking.status not in REVIEWABLE_STATUSES or not stay_is_over(booking.end_date, today):
        return ValidationError(_("Only a stay that is over can be reviewed"), code="review_not_allowed")
    if review_window_closed(booking.end_date, today):
        return ValidationError(_("Review window of %(days)s days after check-out is closed"),
                               code="review_window_closed", params={"days": REVIEW_WINDOW_DAYS})
    if any(review.is_deleted and review.deleted_by_moderator for review in reviews):
        return ValidationError(_("A moderator has deleted the review of this stay"), code="review_removed")
    if any(not review.is_deleted for review in reviews):
        return ValidationError(_("This booking already has a review"), code="review_exists")
    return None


class Review(BaseModel, SoftDeleteModel):
    """Tenant review of a booking: a rating and a comment; deleted softly, one live review per booking."""

    # The tenant changes these fields only by the edit rules (one edit, can_edit()); the admin shows them read-only.
    GUARDED_FIELDS = ("rating", "comment")

    booking = models.ForeignKey("bookings.Booking", on_delete=models.PROTECT, related_name="reviews",
                                verbose_name=_("booking"))
    rating = models.PositiveSmallIntegerField(
        _("rating"), validators=[MinValueValidator(MIN_RATING), MaxValueValidator(MAX_RATING)],
    )
    # As with the listing description: the validator checks the length in the model, the CHECK in the database.
    comment = models.TextField(_("comment"), max_length=COMMENT_MAX_LENGTH, blank=True,
                               validators=[MaxLengthValidator(COMMENT_MAX_LENGTH)])
    # Set by the service when the tenant edits the review; empty means the review was never edited.
    edited_at = models.DateTimeField(_("edited at"), null=True, blank=True)
    # Set by every deletion: True after one in the admin, then the booking takes no new review.
    deleted_by_moderator = models.BooleanField(_("deleted by a moderator"), default=False)

    history = HistoricalRecords()

    class Meta:
        db_table = "reviews"
        verbose_name = _("Review")
        verbose_name_plural = _("Reviews")
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(rating__gte=MIN_RATING, rating__lte=MAX_RATING),
                                   name="review_rating_range"),
            models.CheckConstraint(condition=LessThanOrEqual(Length("comment"), COMMENT_MAX_LENGTH),
                                   name="review_comment_max_length"),
            # One live review per booking: for deleted ones the Case expression gives NULL,
            # and NULLs are not compared in UNIQUE (the same trick as the live listing per address).
            models.UniqueConstraint(F("booking"), Case(When(deleted_at__isnull=True, then=Value(1))),
                                    name="unique_live_review_booking",
                                    violation_error_message=_("This booking already has a review")),
        ]

    def __str__(self) -> str:
        return f"{self.rating}/{MAX_RATING} (booking {self.booking_id})"

    def clean(self) -> None:
        """Check a new review by new_review_error(): its code lets the service answer 409 with it instead of 400."""
        super().clean()
        if not self._state.adding or self.booking_id is None:
            return
        error = new_review_error(self.booking, Review.all_objects.filter(booking_id=self.booking_id))
        if error:
            raise ValidationError({"booking": error})

    def deletion_fields(self) -> list[str]:
        """A deletion saves who has deleted the review as well."""
        return [*super().deletion_fields(), "deleted_by_moderator"]

    # The model answers only "is it allowed by the data"; the review window and the action itself belong to the
    # service. The counts come from facts already stored: edited_at and a softly deleted review of the same booking.
    def can_edit(self) -> bool:
        """Tell whether the review may be edited: it is live, never edited, and its booking has no deleted review."""
        return not self.is_deleted and self.edited_at is None and not self._booking_has_deleted_review()

    def can_delete(self) -> bool:
        """Tell whether the review may be deleted: it is live and its booking has no deleted review."""
        return not self.is_deleted and not self._booking_has_deleted_review()

    def _booking_has_deleted_review(self) -> bool:
        """Tell whether a review of the same booking was deleted before: the one deletion is already spent."""
        return Review.all_objects.filter(booking_id=self.booking_id, deleted_at__isnull=False).exists()
