"""Database queries for the place dictionaries."""

from uuid import UUID

from django.db.models import QuerySet

from apps.listings.models import City, Land


class LocationRepository:
    """Queries for lands and cities: it knows the ORM, but neither HTTP nor the rules of the project."""

    def lands(self) -> QuerySet[Land]:
        """Return all lands, ordered by name."""
        return Land.objects.all()

    def cities(self, land_id: UUID | None = None) -> QuerySet[City]:
        """Return the cities of a land, or all cities, ordered by name."""
        # CitySerializer reads land_name (land.name) and districts: the land comes in the same query (JOIN),
        # the districts of all cities in one second query.
        queryset = City.objects.select_related("land").prefetch_related("districts")
        if land_id is not None:
            queryset = queryset.filter(land_id=land_id)
        return queryset
