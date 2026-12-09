"""The listing service."""

import logging
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.bookings.repositories import BookingRepository
from apps.bookings.services import BookingService
from apps.listings.errors import AddressTakenError, ListingHasBookingsError, ListingNotFoundError
from apps.listings.models import Address, Listing
from apps.listings.repositories import ListingRepository
from apps.listings.services.geocoding import geocode_after_commit
from apps.users.models import User

logger = logging.getLogger(__name__)

# The unique indexes that two listings sent at the same moment to one address run into: the live listing on the
# address, or the address itself when both requests are creating it.
ADDRESS_CONSTRAINTS = ("unique_live_listing_address", "unique_address")


class ListingService:
    """Listing rules: it returns data or raises an error from errors/, and knows nothing about HTTP.

    Every write goes through the service, which calls full_clean() before save().
    """

    def __init__(self, repository: ListingRepository | None = None,
                 booking_repository: BookingRepository | None = None) -> None:
        # The repositories are passed in from outside: a test can substitute its own.
        self.repository = repository or ListingRepository()
        self.booking_repository = booking_repository or BookingRepository()

    def list_listings(self) -> QuerySet[Listing]:
        """Return the public listings with their review counts."""
        return self.repository.catalog()

    def get_listing(self, listing_id: UUID, user: User | None = None) -> Listing:
        """Return a listing this user may see: a public one or their own live one; otherwise ListingNotFoundError."""
        listing = self.repository.visible_listing(listing_id, user)
        if listing is None:
            raise ListingNotFoundError()
        return listing

    def my_listings(self, user: User) -> QuerySet[Listing]:
        """Return all live listings of this owner, hidden ones too."""
        return self.repository.owner_listings(user)

    def create_listing(self, owner: User, data: dict[str, Any]) -> Listing:
        """Create a listing of this owner; the address is found or created, a taken address is AddressTakenError.

        A known address sent with another district is a ValidationError on the address: the district is not lost.
        """
        fields = dict(data)  # a copy: the caller's data stays as it was
        address_data = fields.pop("address")
        try:
            # One transaction: if the listing fails, a new address created for it is rolled back too.
            with transaction.atomic():
                address = self.repository.find_address(address_data)
                if address is None:
                    address = Address(**address_data)
                    address.full_clean()
                    self.repository.create_address(address)
                    geocode_after_commit(address)
                elif address_data.get("district") not in (None, address.district):
                    # The address is found without the district; a district that differs from the stored one
                    # (or a district for an address stored without one) is an error, not silently dropped.
                    raise ValidationError({"address": [_("This address is already registered with another district.")]})
                if self.repository.live_listing_exists_at(address):
                    raise AddressTakenError()
                listing = Listing(owner=owner, address=address, **fields)
                # The model rules and constraints run before save(). The address alone is left out: a taken one is
                # 409 from the check above, and the unique index of the database decides between two listings that
                # come at the same moment.
                listing.full_clean(exclude={"address"})
                self.repository.create(listing)
        except IntegrityError as exc:
            # Both requests passed the check, the unique index let only one of them in. Any other database error
            # is not about the address and stays itself.
            if any(name in str(exc) for name in ADDRESS_CONSTRAINTS):
                raise AddressTakenError() from exc
            raise
        logger.info("Listing %s created by %s", listing.pk, owner.pk)
        return listing

    def update_listing(self, listing: Listing, data: dict[str, Any]) -> Listing:
        """Save the new values of the listing; the address is not among them, so there is no address conflict.

        A listing left hidden keeps no waiting requests: reject_waiting_requests() rejects them in the same transaction.
        """
        for field, value in data.items():
            setattr(listing, field, value)
        listing.full_clean()
        with transaction.atomic():
            # updated_at is set by save() only when it is among the saved fields.
            self.repository.update(listing, [*data, "updated_at"])
            self.reject_waiting_requests(listing)
        logger.info("Listing %s updated: %s", listing.pk, ", ".join(data))
        return listing

    def reject_waiting_requests(self, listing: Listing) -> int:
        """Reject the requests of a hidden listing that wait for an answer; return how many were rejected.

        The owner hides a listing when the stay cannot take place (damage, a fire): a request must not wait for an
        answer that will not come, and its tenant no longer finds the listing in the catalog. Each request is
        rejected as the landlord rejects it: the status rules hold and the tenant gets the mail. A listing shown
        again does not bring them back. Confirmed stays stay: the owner cancels them with a reason.
        """
        if listing.is_active:
            return 0
        bookings = BookingService()
        waiting = self.booking_repository.lock_waiting(listing, timezone.localdate())
        for booking in waiting:
            bookings.reject(booking.pk, listing.owner)
        return len(waiting)

    def delete_listing(self, listing: Listing) -> None:
        """Delete the listing softly; with bookings ahead it is ListingHasBookingsError. Only the admin restores it."""
        with transaction.atomic():
            # The listing row is locked as a new booking locks it: no booking slips in between the check and the
            # deletion.
            self.repository.get_for_update(listing.pk)
            if self.booking_repository.has_upcoming(listing, timezone.localdate()):
                raise ListingHasBookingsError()
            self.repository.soft_delete(listing)
        logger.info("Listing %s deleted", listing.pk)
