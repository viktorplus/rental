"""Booking states for the ?state= parameter of the booking lists."""

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.bookings.choices.booking_status import BookingStatus


class BookingState(models.TextChoices):
    """A group of statuses a client asks for: active bookings or completed ones."""

    ACTIVE = "active", _("Active")
    COMPLETED = "completed", _("Completed")


# The statuses each state stands for.
STATE_STATUSES: dict[str, tuple[str, ...]] = {
    BookingState.ACTIVE: (BookingStatus.PENDING, BookingStatus.CONFIRMED),
    BookingState.COMPLETED: (BookingStatus.COMPLETED,),
}
