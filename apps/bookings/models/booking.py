from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.constants import MAX_DAYS_AHEAD, MAX_NIGHTS
from apps.common.models import BaseModel
from apps.listings.constants import MAX_GUESTS, MIN_GUESTS


class Booking(BaseModel):
    listing = models.ForeignKey("listings.Listing", on_delete=models.PROTECT, related_name="bookings",
                                verbose_name="объявление")
    tenant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bookings",
                               verbose_name="арендатор")
    start_date = models.DateField("заезд")
    end_date = models.DateField("выезд")
    guests = models.PositiveSmallIntegerField("гостей", default=MIN_GUESTS,
                                              validators=[MinValueValidator(MIN_GUESTS), MaxValueValidator(MAX_GUESTS)])
    status = models.CharField("статус", max_length=20, choices=BookingStatus, default=BookingStatus.PENDING)
    total_price = models.DecimalField("сумма, EUR", max_digits=10, decimal_places=2,
                                      validators=[MinValueValidator(Decimal("0.01"))])
    cancelled_at = models.DateTimeField("отменена", null=True, blank=True)

    class Meta:
        db_table = "bookings"
        verbose_name = "бронь"
        verbose_name_plural = "брони"
        ordering = ["-start_date"]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gt=F("start_date")), name="booking_end_after_start"),
            models.CheckConstraint(condition=Q(end_date__lte=F("start_date") + timedelta(days=MAX_NIGHTS)),
                                   name="booking_max_nights"),
            models.CheckConstraint(condition=Q(total_price__gt=0), name="booking_total_price_positive"),
            models.CheckConstraint(condition=Q(status__in=BookingStatus.values), name="booking_status_valid"),
            models.CheckConstraint(condition=Q(guests__gte=MIN_GUESTS, guests__lte=MAX_GUESTS),
                        name="booking_guests_range"),
            models.CheckConstraint(
                condition=Q(status=BookingStatus.CANCELLED, cancelled_at__isnull=False)
                | (~Q(status=BookingStatus.CANCELLED) & Q(cancelled_at__isnull=True)),
                name="booking_cancelled_at_matches_status",
            ),
        ]
        indexes = [
            models.Index(fields=["listing", "start_date", "end_date"], name="booking_listing_dates_idx"),
        ]

    def __str__(self):
        return f"{self.listing} {self.start_date}–{self.end_date} ({self.get_status_display()})"

    def save(self, *args, **kwargs):
        # в save(), а не в clean(): DRF и сериализаторы full_clean() не вызывают clean()
        if self.status != BookingStatus.CANCELLED:
            self.cancelled_at = None
        elif self.cancelled_at is None:
            self.cancelled_at = timezone.now()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if not self._state.adding or self.start_date is None:
            return
        # предел объявления — не CHECK: max_guests лежит в другой таблице
        if self.listing_id and self.guests and self.guests > self.listing.max_guests:
            raise ValidationError({"guests": f"This listing accepts at most {self.listing.max_guests} guests"})
        today = timezone.localdate()
        if self.start_date < today:
            raise ValidationError({"start_date": "Start date cannot be in the past"})
        if self.start_date > today + timedelta(days=MAX_DAYS_AHEAD):
            raise ValidationError({"start_date": f"Start date cannot be more than {MAX_DAYS_AHEAD} days ahead"})
