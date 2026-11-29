"""Database queries for listings."""

from uuid import UUID

from django.db.models import QuerySet

from apps.listings.models import Listing


class ListingRepository:
    """Queries for listings: it knows the ORM, but neither HTTP nor the rules of the project."""

    def public_listings(self) -> QuerySet[Listing]:
        """Return the listings everyone may see: active, not deleted, of a verified landlord; the newest first."""
        # Listing.objects already leaves out deleted listings; hidden ones and those of landlords the admin has not
        # verified yet are cut here.
        # ListingSerializer reads address.city.name, address.city.land.name and address.district.name: the address,
        # city, land and district come in the same query (JOIN), not in a query per listing. owner is only its id.
        return (
            Listing.objects.filter(is_active=True, owner__landlord_verified_at__isnull=False)
            .select_related("address__city__land", "address__district")
            .order_by("-created_at")
        )

    def get_public_listing(self, listing_id: UUID) -> Listing | None:
        """Return the public listing with this pk, or None: what to do then is the service's choice."""
        # first() instead of get(): no record gives None, not an exception.
        return self.public_listings().filter(pk=listing_id).first()
