"""The booking service."""

import logging
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.bookings.choices import STATE_STATUSES, BookingStatus
from apps.bookings.constants import MAX_PENDING_BOOKINGS
from apps.bookings.errors import BookingNotFoundError, DatesUnavailableError, OwnListingError, PendingLimitError
from apps.bookings.models import Booking
from apps.bookings.repositories import BookingRepository
from apps.listings.errors import ListingNotFoundError
from apps.listings.repositories import ListingRepository
from apps.users.models import User

logger = logging.getLogger(__name__)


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
            if listing.owner_id == tenant.pk:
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
        logger.info("Booking %s created: listing %s, %s - %s", booking.pk, listing.pk, booking.start_date,
                    booking.end_date)
        return booking

    def list_mine(self, user: User, state: str | None = None) -> QuerySet[Booking]:
        """Return the bookings of the user as a tenant; state narrows them to active or completed ones."""
        return self.repository.for_tenant(user, STATE_STATUSES.get(state))

    def list_incoming(self, user: User, state: str | None = None) -> QuerySet[Booking]:
        """Return the bookings of the user's listings; state narrows them to active or completed ones."""
        return self.repository.incoming(user, STATE_STATUSES.get(state))

    def get_booking(self, booking_id: UUID) -> Booking:
        """Return the booking; an unknown one is BookingNotFoundError. Who may see it decides the permission."""
        booking = self.repository.get(booking_id)
        if booking is None:
            raise BookingNotFoundError()
        return booking
