from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.models import BaseModel
from apps.reviews.constants import MAX_RATING, MIN_RATING, REVIEW_WINDOW_DAYS, REVIEWABLE_STATUSES


class Review(BaseModel):
    booking = models.OneToOneField("bookings.Booking", on_delete=models.PROTECT, related_name="review",
                                   verbose_name="бронь")
    rating = models.PositiveSmallIntegerField(
        "оценка", validators=[MinValueValidator(MIN_RATING), MaxValueValidator(MAX_RATING)],
    )
    comment = models.TextField("комментарий", blank=True)

    class Meta:
        db_table = "reviews"
        verbose_name = "отзыв"
        verbose_name_plural = "отзывы"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(rating__gte=MIN_RATING, rating__lte=MAX_RATING),
                                   name="review_rating_range"),
        ]

    def __str__(self):
        return f"{self.rating}/{MAX_RATING} (booking {self.booking_id})"

    def clean(self):
        super().clean()
        if not self._state.adding or self.booking_id is None:
            return
        today = timezone.localdate()
        if self.booking.status not in REVIEWABLE_STATUSES or today < self.booking.end_date:
            raise ValidationError({"booking": "Only a stay that is over can be reviewed"})
        if today > self.booking.end_date + timedelta(days=REVIEW_WINDOW_DAYS):
            raise ValidationError({"booking": f"Review window of {REVIEW_WINDOW_DAYS} days after check-out is closed"})
