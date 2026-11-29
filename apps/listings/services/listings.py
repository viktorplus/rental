"""The listing service."""

from uuid import UUID

from django.db.models import QuerySet

from apps.listings.errors import ListingNotFoundError
from apps.listings.models import Listing
from apps.listings.repositories import ListingRepository


class ListingService:
    """Listing rules: it returns data or raises an error from errors/, and knows nothing about HTTP.

    Every write added later goes through a service, which calls full_clean() before save().
    """

    def __init__(self, repository: ListingRepository | None = None) -> None:
        # The repository is passed in from outside: a test can substitute its own.
        self.repository = repository or ListingRepository()

    def list_listings(self) -> QuerySet[Listing]:
        """Return the public listings."""
        return self.repository.public_listings()

    def get_listing(self, listing_id: UUID) -> Listing:
        """Return a public listing; a deleted, hidden, unverified-owner or unknown one is ListingNotFoundError."""
        listing = self.repository.get_public_listing(listing_id)
        if listing is None:
            raise ListingNotFoundError()
        return listing
