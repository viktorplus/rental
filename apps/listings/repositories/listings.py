"""Database queries for listings."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db.models import Count, OuterRef, Q, QuerySet, Subquery, Value
from django.db.models.functions import Coalesce, Lower

from apps.common.repositories import count_people
from apps.listings.models import Address, Listing
from apps.reviews.repositories import ReviewRepository
from apps.users.models import User, landlords


class ListingRepository:
    """Queries for listings: it knows the ORM, but neither HTTP nor the rules of the project."""

    def public_listings(self) -> QuerySet[Listing]:
        """Return the listings everyone may see: active, not deleted, of an active verified landlord; newest first."""
        # Listing.objects already leaves out deleted listings; hidden ones are cut here, and so are those of an owner
        # the admin has turned off, has not verified yet, or who is not a landlord (landlords()).
        # ListingSerializer reads address.city.name, address.city.land.name and address.district.name: the address,
        # city, land and district come in the same query (JOIN), not in a query per listing. is_mine compares owner_id.
        return (
            Listing.objects.filter(is_active=True, owner__is_active=True, owner__landlord_verified_at__isnull=False,
                                   owner__in=landlords(User.objects.all()))
            .select_related("address__city__land", "address__district")
            .order_by("-created_at")
        )

    def catalog(self) -> QuerySet[Listing]:
        """Return the public listings with the numbers of reviews and visits of each, for the catalog list."""
        return self._with_counts(self.public_listings())

    def translatable(self, failed_before: datetime) -> QuerySet[Listing]:
        """Return the public listings with their translations: a text nobody else sees is not sent to the model.

        A listing the model failed on comes back only if that was before failed_before.
        """
        return (self.public_listings()
                .filter(Q(translation_failed_at__isnull=True) | Q(translation_failed_at__lt=failed_before))
                .prefetch_related("translations"))

    def save_translation_failure(self, listing: Listing, failed_at: datetime) -> None:
        """Remember when the model failed on the translation of the listing."""
        # guard: a failure of the model is no change of the listing: neither updated_at nor the history moves
        Listing.objects.filter(pk=listing.pk).update(translation_failed_at=failed_at)

    def most_viewed(self, limit: int) -> QuerySet[Listing]:
        """Return not more than limit public listings visited by the most people, then the newest."""
        # pk last: listings with the same number of visitors and creation time keep one order
        return self.catalog().order_by("-views_count", "-created_at", "pk")[:limit]

    def get_public_listing(self, listing_id: UUID) -> Listing | None:
        """Return the public listing with this pk, or None: what to do then is the service's choice."""
        # first() instead of get(): no record gives None, not an exception.
        return self.public_listings().filter(pk=listing_id).first()

    def get_public_for_update(self, listing_id: UUID) -> Listing | None:
        """Return the public listing with this pk and lock its row until the transaction ends, or None."""
        # SELECT ... FOR UPDATE: a second transaction that asks for the same row waits for this one to end.
        # of=("self",) locks only the listing row, not the address, city and land rows of the JOIN.
        # Works only inside transaction.atomic(); SQLite has no row locks and ignores it.
        return self.public_listings().select_for_update(of=("self",)).filter(pk=listing_id).first()

    def get_for_update(self, listing_id: UUID) -> Listing | None:
        """Return the live listing with this pk and lock its row until the transaction ends, or None."""
        # The same row lock that a new booking takes: a booking and a deletion of one listing go one after the other.
        return Listing.objects.select_for_update().filter(pk=listing_id).first()

    def owner_listings(self, user: User) -> QuerySet[Listing]:
        """Return all live listings of this owner, hidden ones and unverified ones too, with their counts."""
        return self._with_counts(self._owned_by(user))

    def visible_listing(self, listing_id: UUID, user: User | None) -> Listing | None:
        """Return the listing with this pk if this user may see it: a public one, or their own live one."""
        if user is None or not user.is_authenticated:
            return self._with_counts(self.public_listings()).filter(pk=listing_id).first()
        # One query: public OR own. A deleted listing is in neither, Listing.objects leaves it out. The counts are
        # added after the OR: the two querysets are combined while they are plain.
        return self._with_counts(self.public_listings() | self._owned_by(user)).filter(pk=listing_id).first()

    def _owned_by(self, user: User) -> QuerySet[Listing]:
        """Return all live listings of this owner; the newest first."""
        # The same JOIN as in public_listings(): ListingSerializer reads the address, city, land and district.
        return (
            Listing.objects.filter(owner=user)
            .select_related("address__city__land", "address__district")
            # pk last: listings created at the same moment keep one order, the pages do not overlap
            .order_by("-created_at", "pk")
        )

    def _with_counts(self, listings: QuerySet[Listing]) -> QuerySet[Listing]:
        """Add reviews_count (live reviews of the pair "full address + owner") and views_count (visitors).

        The photos and the translations come in one query each for the whole page.
        """
        # A subquery per row, not a JOIN with Count: the reviews of earlier listings of the pair count too, and the
        # rows of the list are not multiplied. GROUP BY the owner inside gives one row: the count, or none (then 0).
        reviews = (
            ReviewRepository().of_pair(OuterRef("address_id"), OuterRef("owner_id"))
            .order_by().values("booking__listing__owner").annotate(total=Count("pk")).values("total")
        )
        # The visits by a JOIN and GROUP BY listing, counted as people (count_people), as the popular searches are:
        # one person opening the card again does not push it up.
        return listings.annotate(reviews_count=Coalesce(Subquery(reviews), 0),
                                 views_count=count_people("visits__user")).prefetch_related("photos", "translations")

    def find_address(self, data: dict[str, Any]) -> Address | None:
        """Return the address with these parts, compared the way the unique_address constraint compares them."""
        # unique_address compares the city, the postal code and the lower case of street, house and apartment.
        # The same comparison here: the address the database would call a duplicate is found, not created again.
        return (
            Address.objects.alias(street_key=Lower("street"), house_key=Lower("house_number"),
                                  apartment_key=Lower("apartment"))
            .filter(city=data["city"], postal_code=data["postal_code"], street_key=Lower(Value(data["street"])),
                    house_key=Lower(Value(data["house_number"])),
                    apartment_key=Lower(Value(data.get("apartment", ""))))
            .first()
        )

    def create_address(self, address: Address) -> Address:
        """Save a new address."""
        address.save()
        return address

    def update_address(self, address: Address, fields: Iterable[str]) -> Address:
        """Save only these fields of the address."""
        address.save(update_fields=list(fields))
        return address

    def addresses_without_coordinates(self) -> QuerySet[Address]:
        """Return the addresses without coordinates, the oldest first, with their cities (the geocoder reads them)."""
        # pk last: addresses created at the same moment keep one order
        return Address.objects.filter(latitude__isnull=True).select_related("city").order_by("created_at", "pk")

    def live_listing_exists_at(self, address: Address) -> bool:
        """Answer whether a live listing stands at this address; a deleted one does not count."""
        return Listing.objects.filter(address=address).exists()

    def create(self, listing: Listing) -> Listing:
        """Save a new listing."""
        listing.save()
        return listing

    def update(self, listing: Listing, fields: Iterable[str]) -> Listing:
        """Save only these fields of the listing."""
        listing.save(update_fields=list(fields))
        return listing

    def soft_delete(self, listing: Listing) -> None:
        """Mark the listing deleted: the row stays with deleted_at, Listing.objects no longer returns it."""
        listing.delete()
