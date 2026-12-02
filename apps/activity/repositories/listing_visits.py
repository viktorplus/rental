"""Database queries for listing visits."""

from apps.activity.models import ListingVisit


class ListingVisitRepository:
    """Queries for listing visits: it knows the ORM, but neither HTTP nor the rules of the project."""

    def create(self, visit: ListingVisit) -> ListingVisit:
        """Save a new listing visit."""
        visit.save()
        return visit
