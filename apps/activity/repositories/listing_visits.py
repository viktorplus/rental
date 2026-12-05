"""Database queries for listing visits."""

from datetime import datetime

from apps.activity.models import ListingVisit
from apps.listings.models import Listing
from apps.users.models import User


class ListingVisitRepository:
    """Queries for listing visits: it knows the ORM, but neither HTTP nor the rules of the project."""

    def touch(self, user: User, listing: Listing, now: datetime) -> ListingVisit:
        """Store the visit at now: a new pair gets both dates, a known one only a new last_viewed_at."""
        # get_or_create inserts in a savepoint: when another request has inserted the same pair after the lookup, the
        # unique constraint refuses the second row and get_or_create reads the pair that won, no error and no duplicate.
        visit, created = ListingVisit.objects.get_or_create(
            listing=listing, user=user, defaults={"first_viewed_at": now, "last_viewed_at": now})
        if not created:
            visit.last_viewed_at = now
            visit.save(update_fields=["last_viewed_at", "updated_at"])
        return visit
