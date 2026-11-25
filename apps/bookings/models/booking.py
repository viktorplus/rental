from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.constants import MAX_DAYS_AHEAD, MAX_NIGHTS
from apps.common.models import BaseModel


class Booking(BaseModel):
    """Бронь объявления на даты [start_date, end_date): в день выезда жильё уже свободно.
    Брони не удаляются: отменённая бронь получает статус cancelled, неотвеченная к заезду — expired,
    и остаётся в истории."""

    # PROTECT: объявление и пользователя с бронями удалить нельзя (объявление удаляется мягко).
    listing = models.ForeignKey("listings.Listing", on_delete=models.PROTECT, related_name="bookings",
                                verbose_name="объявление")
    tenant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bookings",
                               verbose_name="арендатор")
    start_date = models.DateField("заезд")
    end_date = models.DateField("выезд")
    status = models.CharField("статус", max_length=20, choices=BookingStatus, default=BookingStatus.PENDING)
    # Цена на момент брони: владелец может потом поменять цену объявления, а сумма брони — нет.
    total_price = models.DecimalField("сумма, EUR", max_digits=10, decimal_places=2,
                                      validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        db_table = "bookings"
        verbose_name = "бронь"
        verbose_name_plural = "брони"
        ordering = ["-start_date"]
        constraints = [
            # Правила, которые зависят только от полей самой строки, — в базе
            models.CheckConstraint(condition=Q(end_date__gt=F("start_date")), name="booking_end_after_start"),
            models.CheckConstraint(condition=Q(end_date__lte=F("start_date") + timedelta(days=MAX_NIGHTS)),
                                   name="booking_max_nights"),
            models.CheckConstraint(condition=Q(total_price__gt=0), name="booking_total_price_positive"),
            models.CheckConstraint(condition=Q(status__in=BookingStatus.values), name="booking_status_valid"),
        ]
        indexes = [
            # Проверка пересечения дат (шаг 17): listing = ? AND start_date < ? AND end_date > ?
            models.Index(fields=["listing", "start_date", "end_date"], name="booking_listing_dates_idx"),
        ]

    def __str__(self):
        return f"{self.listing} {self.start_date}–{self.end_date} ({self.get_status_display()})"

    def clean(self):
        # Правила с «сегодня» — только для новой брони: прошлая бронь (её правят в админке, создаёт seed)
        # законно лежит в прошлом. clean() вызывают full_clean(), админка и формы, но не objects.create().
        if not self._state.adding or self.start_date is None:
            return
        today = timezone.localdate()  # дата по TIME_ZONE (Europe/Berlin), а не по UTC
        if self.start_date < today:
            raise ValidationError({"start_date": "Start date cannot be in the past"})
        if self.start_date > today + timedelta(days=MAX_DAYS_AHEAD):
            raise ValidationError({"start_date": f"Start date cannot be more than {MAX_DAYS_AHEAD} days ahead"})