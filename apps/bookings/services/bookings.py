"""The booking service."""

import logging
from datetime import date, timedelta
from functools import partial
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext_lazy as _

from apps.bookings.choices import STATE_STATUSES, BookingStatus
from apps.bookings.constants import CANCELLATION_DEADLINE_DAYS, MAX_PENDING_BOOKINGS
from apps.bookings.errors import (
    BookingExpiredError,
    BookingNotFoundError,
    CancellationDeadlineError,
    CancellationReasonRequiredError,
    DatesUnavailableError,
    InvalidStatusTransitionError,
    OwnListingError,
    PendingLimitError,
)
from apps.bookings.models import Booking, books_own_listing
from apps.bookings.repositories import BookingRepository
from apps.bookings.services.notifications import notify_booking_party
from apps.listings.errors import ListingNotFoundError
from apps.listings.repositories import ListingRepository
from apps.users.models import User

logger = logging.getLogger(__name__)

# What a status change saves: the status and the cancellation fields that clean() aligns with it.
STATUS_FIELDS = ("status", "cancelled_at", "cancellation_reason", "updated_at")


class BookingService:
    """Booking rules: it returns data or raises an error from errors/, and knows nothing about HTTP."""

    def __init__(self, repository: BookingRepository | None = None,
                 listing_repository: ListingRepository | None = None) -> None:
        # The repositories are passed in from outside: a test can substitute its own.
        self.repository = repository or BookingRepository()
        self.listing_repository = listing_repository or ListingRepository()

    def create_booking(self, tenant: User, data: dict[str, Any]) -> Booking:
        """Create a pending booking of the tenant; the rules run in this order, each with its own error."""
        today = timezone.localdate()
        with transaction.atomic():
            # The tenant row stays locked until the transaction ends: a second request of the same tenant, even for
            # another listing, waits here and counts the waiting requests only after this one is saved.
            # Always the tenant first, then the listing: one order everywhere, so two bookings never wait for
            # each other's lock.
            self.repository.lock_tenant(tenant.pk)
            # The listing row stays locked as well: a second booking of the same listing waits here and checks
            # the dates only after this one is saved. Without the locks both would see free dates and room in the limit.
            listing = self.listing_repository.get_public_for_update(data["listing"])
            if listing is None:
                raise ListingNotFoundError()
            if books_own_listing(tenant.pk, listing):
                raise OwnListingError()
            if self.repository.count_pending(tenant, today) >= MAX_PENDING_BOOKINGS:
                raise PendingLimitError()
            if self.repository.has_overlap(listing, data["start_date"], data["end_date"], today):
                raise DatesUnavailableError()
            # The night price is copied from the listing: a later price change does not touch this booking.
            booking = Booking(**{**data, "listing": listing, "tenant": tenant, "price_per_night": listing.price,
                                 "status": BookingStatus.PENDING})
            # DRF does not call the model rules on save: full_clean() runs the fields, clean() and the constraints.
            booking.full_clean()
            self.repository.create(booking)
            # The mail goes after the commit: a rolled back booking sends nothing, and a mail failure cannot undo it.
            transaction.on_commit(partial(notify_booking_party, booking, tenant))
        logger.info("Booking %s created: listing %s, %s - %s", booking.pk, listing.pk, booking.start_date,
                    booking.end_date)
        return booking

    def list_mine(self, user: User, state: str | None = None) -> QuerySet[Booking]:
        """Return the bookings of the user as a tenant; state narrows them to active or completed ones."""
        return self.repository.for_tenant(user, STATE_STATUSES.get(state))

    def list_incoming(self, user: User, state: str | None = None, listing: UUID | None = None) -> QuerySet[Booking]:
        """Return the bookings of the user's listings or of this one; state narrows them as in list_mine()."""
        return self.repository.incoming(user, timezone.localdate(), STATE_STATUSES.get(state), listing)

    def get_booking(self, booking_id: UUID) -> Booking:
        """Return the booking; an unknown one is BookingNotFoundError. Who may see it decides the permission."""
        booking = self.repository.get(booking_id)
        if booking is None:
            raise BookingNotFoundError()
        return booking

    def confirm(self, booking_id: UUID, user: User) -> Booking:
        """The landlord confirms a request; a request whose check-in day has passed is BookingExpiredError."""
        return self._change_status(booking_id, user, BookingStatus.CONFIRMED)

    def reject(self, booking_id: UUID, user: User) -> Booking:
        """The landlord rejects a request."""
        return self._change_status(booking_id, user, BookingStatus.REJECTED)

    def cancel(self, booking_id: UUID, user: User, reason: str = "") -> Booking:
        """A side cancels the booking: the transition, then the deadline, then the reason are checked."""
        return self._change_status(booking_id, user, BookingStatus.CANCELLED, reason.strip())

    def complete_bookings(self) -> tuple[int, int]:
        """Complete the stays whose check-out day has come and expire the requests nobody answered in time.

        Returns how many bookings were completed and how many expired; a second run finds nothing to do.
        """
        today = timezone.localdate()
        completed = self._move_all(self.repository.ended_confirmed(today), BookingStatus.COMPLETED)
        expired = self._move_all(self.repository.stale_requests(today), BookingStatus.EXPIRED)
        logger.info("Bookings completed: %s, expired: %s", completed, expired)
        return completed, expired

    def _move_all(self, bookings: QuerySet[Booking], status: str) -> int:
        """Move each booking to the status one by one; return how many were moved."""
        count = 0
        for booking in bookings:
            booking.status = status
            # full_clean() and save() for every booking, not one UPDATE: the transition table holds for the command.
            booking.full_clean()
            self.repository.update(booking, STATUS_FIELDS)
            count += 1
        return count

    def _change_status(self, booking_id: UUID, user: User, status: str, reason: str = "") -> Booking:
        """Move the booking to the new status under the lock of its row; each failed rule is its own error."""
        today = timezone.localdate()
        with transaction.atomic():
            # The row is read again under the lock: two answers to one request at the same moment are made one
            # after the other, and the second one sees the status the first one saved.
            booking = self.repository.get_for_update(booking_id)
            if booking is None:
                raise BookingNotFoundError()
            if not Booking.allows_transition(booking.status, status):
                raise InvalidStatusTransitionError(_("Cannot change status from %(old)s to %(new)s")
                                                   % {"old": booking.get_status_display(),
                                                      "new": BookingStatus(status).label})
            if status == BookingStatus.CONFIRMED and booking.start_date < today:
                raise BookingExpiredError()
            if status == BookingStatus.CANCELLED:
                self._check_cancellation(booking, user, today, reason)
            booking.status = status
            booking.cancellation_reason = reason
            # clean() aligns the cancellation time with the status and checks the move once more.
            booking.full_clean()
            self.repository.update(booking, STATUS_FIELDS)
            transaction.on_commit(partial(notify_booking_party, booking, user))
        logger.info("Booking %s is %s now, by %s", booking.pk, status, user.pk)
        return booking

    @staticmethod
    def _check_cancellation(booking: Booking, user: User, today: date, reason: str) -> None:
        """Check a cancellation: who cancels which booking until when; a landlord gives a reason."""
        if user.pk == booking.tenant_id:
            # The tenant cancels a request or a confirmed booking until the deadline before check-in.
            deadline = booking.start_date - timedelta(days=CANCELLATION_DEADLINE_DAYS)
            if today > deadline:
                raise CancellationDeadlineError(_("A tenant can cancel until %(deadline)s, %(days)s day(s) before "
                                                  "check-in.") % {"deadline": date_format(deadline),
                                                                   "days": CANCELLATION_DEADLINE_DAYS})
            return
        # The landlord cancels only a confirmed booking: a request he rejects.
        if booking.status != BookingStatus.CONFIRMED:
            raise InvalidStatusTransitionError(_("A landlord rejects a pending request instead of cancelling it."))
        if today >= booking.start_date:
            raise CancellationDeadlineError(_("A landlord can cancel only before the check-in day."))
        if not reason:
            raise CancellationReasonRequiredError()
