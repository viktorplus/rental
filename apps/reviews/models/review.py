from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from apps.common.models import BaseModel
from apps.reviews.constants import MAX_RATING, MIN_RATING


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
        return f"{self.rating}/{MAX_RATING} — {self.booking}"
