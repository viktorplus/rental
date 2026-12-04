"""Database queries for listing visits."""

from datetime import datetime

from apps.activity.models import ListingVisit
from apps.listings.models import Listing
from apps.users.models import User


class ListingVisitRepository:
    """Queries for listing visits: it knows the ORM, but neither HTTP nor the rules of the project."""

    def create(self, visit: ListingVisit) -> ListingVisit:
        """Save a new listing visit."""
        visit.save()
        return visit

    def exists_since(self, user: User, listing: Listing, since: datetime) -> bool:
        """Answer whether a visit of the listing by this user has been recorded since this time."""
        return ListingVisit.objects.filter(user=user, listing=listing, created_at__gt=since).exists()
