"""Housing booking for dates."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.functional import Promise, cached_property
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.bookings.choices import STATUS_TRANSITIONS, BookingStatus
from apps.bookings.constants import CANCELLATION_DEADLINE_DAYS, MAX_DAYS_AHEAD, MAX_NIGHTS, REQUEST_ANSWER_HOURS
from apps.bookings.errors import CancellationDeadlineError, InvalidStatusTransitionError
from apps.common.errors import DomainError
from apps.common.models import BaseModel
from apps.listings.constants import MAX_GUESTS, MIN_GUESTS, MIN_PRICE
from apps.listings.models import Listing
from apps.users.constants import TENANT_PERMISSION

if TYPE_CHECKING:
    from apps.reviews.models import Review
    from apps.users.models import User


def stay_is_over(end_date: date, today: date) -> bool:
    """The stay is over once its check-out day has come: from that day on a booking may be completed.

    The one definition of the rule: a check of one booking in Python calls it and sends no query.
    """
    return end_date <= today


def stay_over(today: date) -> Q:
    """The bookings whose stay is over: stay_is_over() as a query condition, the same comparison of end_date.

    A test keeps the two forms equal; complete_bookings picks the stays to complete by it.
    """
    return Q(end_date__lte=today)


def request_is_stale(start_date: date, created_at: datetime, now: datetime) -> bool:
    """Tell whether a request waits for an answer no longer: its answer time or its check-in day has passed.

    The answer time is REQUEST_ANSWER_HOURS from the creation of the request; on the check-in day itself, within that
    time, the landlord can still answer. The one definition of the rule: a check of one request in Python calls it
    and sends no query.
    """
    return start_date < timezone.localdate(now) or created_at <= now - timedelta(hours=REQUEST_ANSWER_HOURS)


def stale_request(now: datetime) -> Q:
    """The bookings past their answer time: request_is_stale() as a query condition, the same two comparisons.

    A test keeps the two forms equal; only a pending request is judged by it.
    """
    return Q(start_date__lt=timezone.localdate(now)) | Q(created_at__lte=now - timedelta(hours=REQUEST_ANSWER_HOURS))


def books_own_listing(tenant_id: UUID | None, listing: Listing) -> bool:
    """Tell whether the tenant would book a listing of their own: nobody books their own housing."""
    return listing.is_owned_by(tenant_id)


# An error text: a lazy gettext_lazy string, or a plain str once a lazy one is formatted with %.
type ErrorText = str | Promise


def new_booking_date_errors(start_date: date | None, end_date: date | None, today: date) -> dict[str, ErrorText]:
    """Check the dates of a new booking; return the error text by field (start_date, end_date), empty if they fit.

    Check-out after check-in and at most MAX_NIGHTS nights, check-in neither in the past nor more than MAX_DAYS_AHEAD
    days ahead; each check runs once its dates are set. Booking.clean() and the free dates filter of the catalog both
    call it, so the catalog refuses exactly the dates a booking refuses.
    """
    errors: dict[str, ErrorText] = {}
    if start_date and end_date:
        nights = (end_date - start_date).days
        if nights < 1:
            errors["end_date"] = _("Check-out must be after check-in")
        elif nights > MAX_NIGHTS:
            errors["end_date"] = _("Booking cannot be longer than %(nights)s nights") % {"nights": MAX_NIGHTS}
    if start_date and start_date < today:
        errors["start_date"] = _("Start date cannot be in the past")
    elif start_date and start_date > today + timedelta(days=MAX_DAYS_AHEAD):
        errors["start_date"] = _("Start date cannot be more than %(days)s days ahead") % {"days": MAX_DAYS_AHEAD}
    return errors


class Booking(BaseModel):
    """Booking: a tenant takes a listing from the check-in date to the check-out date."""

    # Where a status may move to (the table lives with the statuses); clean() checks every status change by
    # allows_transition(), and the services call full_clean() before they save a new status.
    ALLOWED_TRANSITIONS = STATUS_TRANSITIONS

    listing = models.ForeignKey("listings.Listing", on_delete=models.PROTECT, related_name="bookings",
                                verbose_name=_("listing"))
    tenant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bookings",
                               verbose_name=_("tenant"))
    start_date = models.DateField(_("check-in"))
    end_date = models.DateField(_("check-out"))
    guests = models.PositiveSmallIntegerField(_("guests"), default=MIN_GUESTS,
                                              validators=[MinValueValidator(MIN_GUESTS), MaxValueValidator(MAX_GUESTS)])
    status = models.CharField(_("status"), max_length=20, choices=BookingStatus, default=BookingStatus.PENDING)
    # A copy of the listing price at booking time: the owner may change the price later, the booking keeps its own.
    price_per_night = models.DecimalField(_("price per night, EUR"), max_digits=8, decimal_places=2,
                                          validators=[MinValueValidator(MIN_PRICE)])
    cancelled_at = models.DateTimeField(_("cancelled at"), null=True, blank=True)
    # An empty string rather than NULL, as Django does for strings. The reason does not tell who cancelled:
    # a tenant may give one too.
    cancellation_reason = models.CharField(_("cancellation reason"), max_length=500, blank=True, default="")

    history = HistoricalRecords()

    class Meta:
        db_table = "bookings"
        verbose_name = _("Booking")
        verbose_name_plural = _("Bookings")
        ordering = ["-start_date"]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gt=F("start_date")), name="booking_end_after_start"),
            models.CheckConstraint(condition=Q(end_date__lte=F("start_date") + timedelta(days=MAX_NIGHTS)),
                                   name="booking_max_nights"),
            models.CheckConstraint(condition=Q(price_per_night__gt=0), name="booking_price_per_night_positive"),
            models.CheckConstraint(condition=Q(status__in=BookingStatus.values), name="booking_status_valid"),
            models.CheckConstraint(condition=Q(guests__gte=MIN_GUESTS, guests__lte=MAX_GUESTS),
                                   name="booking_guests_range"),
            # A cancelled booking has a cancellation time, and only it has one.
            models.CheckConstraint(
                condition=Q(status=BookingStatus.CANCELLED, cancelled_at__isnull=False)
                | (~Q(status=BookingStatus.CANCELLED) & Q(cancelled_at__isnull=True)),
                name="booking_cancelled_at_matches_status",
            ),
            models.CheckConstraint(condition=Q(status=BookingStatus.CANCELLED) | Q(cancellation_reason=""),
                                   name="booking_reason_only_when_cancelled"),
        ]
        indexes = [
            models.Index(fields=["listing", "start_date", "end_date"], name="booking_listing_dates_idx"),
        ]

    def __str__(self) -> str:
        # Dates and status only: the listing title would cost one more query for every row of a list.
        return f"{self.start_date}–{self.end_date} ({self.get_status_display()})"

    @property
    def nights(self) -> int | None:
        """Number of nights between check-in and check-out; None while a date is missing."""
        if self.start_date is None or self.end_date is None:
            return None
        return (self.end_date - self.start_date).days

    @property
    def total_price(self) -> Decimal | None:
        """Sum of the booking: night price times nights; None while the price or a date is missing."""
        nights = self.nights
        if self.price_per_night is None or nights is None:
            return None
        return self.price_per_night * nights

    @cached_property
    def all_reviews(self) -> list["Review"]:
        """Every review of the booking, deleted ones too; BookingRepository loads them for a whole page at once."""
        return list(self.reviews(manager="all_objects").all())

    def align_cancellation(self) -> None:
        """Make the cancellation fields follow the status: a cancelled booking gets its time, others lose both."""
        if self.status != BookingStatus.CANCELLED:
            self.cancelled_at = None
            self.cancellation_reason = ""
        elif self.cancelled_at is None:
            self.cancelled_at = timezone.now()

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Align the cancellation fields with the status, then save the booking."""
        # A safety net for writes that skip full_clean(): DRF and bulk scripts call save() only.
        self.align_cancellation()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        """Check the status change of a saved booking, align the cancellation fields, then the dates and a new one."""
        super().clean()
        # The status change first: a refused change leaves the cancellation fields of the object as they were.
        if not self._state.adding:
            self._check_status_change()
        # Here, before full_clean() checks the database constraints: a booking just switched to cancelled already
        # has its cancellation time, so booking_cancelled_at_matches_status passes.
        self.align_cancellation()
        self._check_dates()
        if self._state.adding:
            self._check_new_booking()

    def _check_dates(self) -> None:
        """Check-out after check-in and at most MAX_NIGHTS nights: the end_date rule of new_booking_date_errors()."""
        error = new_booking_date_errors(self.start_date, self.end_date, timezone.localdate()).get("end_date")
        if error:
            raise ValidationError({"end_date": error})

    def _check_new_booking(self) -> None:
        """Check a new booking: roles, status pending, guests within the listing limit, check-in up to a year ahead."""
        # Roles are checked by permission, not by group name; each check runs only when its field is set.
        if self.listing_id and books_own_listing(self.tenant_id, self.listing):
            raise ValidationError({"listing": _("You cannot book your own listing")})
        if self.tenant_id and not self.tenant.has_perm(TENANT_PERMISSION):
            raise ValidationError({"tenant": _("Only a tenant can book a listing")})
        if self.status != BookingStatus.PENDING:
            raise ValidationError({"status": _("A new booking must be pending")})
        # The listing limit is not a CHECK: max_guests lives in another table.
        if self.listing_id and self.guests and self.guests > self.listing.max_guests:
            raise ValidationError({"guests": _("This listing accepts at most %(max_guests)s guests")
                                   % {"max_guests": self.listing.max_guests}})
        error = new_booking_date_errors(self.start_date, self.end_date, timezone.localdate()).get("start_date")
        if error:
            raise ValidationError({"start_date": error})

    @classmethod
    def allows_transition(cls, old: str, new: str) -> bool:
        """Tell whether a booking may move from the old status to the new one: the ALLOWED_TRANSITIONS table."""
        return new in cls.ALLOWED_TRANSITIONS[old]

    def _check_status_change(self) -> None:
        """Check a status change of a saved booking by allows_transition(); completed only once the stay is over.

        The old status takes one query.
        """
        old = Booking.objects.filter(pk=self.pk).values_list("status", flat=True).first()
        if old and old != self.status and not self.allows_transition(old, self.status):
            raise ValidationError({"status": _("Cannot change status from %(old)s to %(new)s")
                                   % {"old": BookingStatus(old).label, "new": self.get_status_display()}})
        if (self.status == BookingStatus.COMPLETED and self.end_date
                and not stay_is_over(self.end_date, timezone.localdate())):
            raise ValidationError({"status": _("A booking is completed only once its check-out day has come")})


def transition_error(booking: Booking, status: str) -> InvalidStatusTransitionError | None:
    """Return why the booking cannot move to the status by the transition table, or None if it can."""
    if Booking.allows_transition(booking.status, status):
        return None
    return InvalidStatusTransitionError(_("Cannot change status from %(old)s to %(new)s")
                                        % {"old": booking.get_status_display(), "new": BookingStatus(status).label})


def cancellation_error(booking: Booking, user: "User", today: date) -> DomainError | None:
    """Return why the user cannot cancel the booking today, or None if he can; the reason is checked apart.

    The one rule of a cancellation: the service raises the error, BookingSerializer.can_cancel shows whether there is
    one, so the client offers the cancel exactly when the service accepts it.
    """
    error = transition_error(booking, BookingStatus.CANCELLED)
    if error is not None:
        return error
    if user.pk == booking.tenant_id:
        # The tenant cancels a request or a confirmed booking until the deadline before check-in.
        deadline = booking.start_date - timedelta(days=CANCELLATION_DEADLINE_DAYS)
        if today > deadline:
            return CancellationDeadlineError(_("A tenant can cancel until %(deadline)s, %(days)s day(s) before "
                                               "check-in.") % {"deadline": date_format(deadline),
                                                                "days": CANCELLATION_DEADLINE_DAYS})
        return None
    # The landlord cancels only a confirmed booking: a request he rejects.
    if booking.status != BookingStatus.CONFIRMED:
        return InvalidStatusTransitionError(_("A landlord rejects a pending request instead of cancelling it."))
    if today >= booking.start_date:
        return CancellationDeadlineError(_("A landlord can cancel only before the check-in day."))
    return None

