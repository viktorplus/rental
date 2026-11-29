"""The place dictionary service."""

from uuid import UUID

from django.db.models import QuerySet

from apps.listings.models import City, Land
from apps.listings.repositories import LocationRepository


class LocationService:
    """Reading the place dictionaries: it takes data from the repository and knows nothing about HTTP."""

    def __init__(self, repository: LocationRepository | None = None) -> None:
        # The repository is passed in from outside: a test can substitute its own.
        self.repository = repository or LocationRepository()

    def list_lands(self) -> QuerySet[Land]:
        """Return all lands."""
        return self.repository.lands()

    def list_cities(self, land_id: UUID | None = None) -> QuerySet[City]:
        """Return the cities of a land; an unknown land simply has no cities."""
        return self.repository.cities(land_id)
