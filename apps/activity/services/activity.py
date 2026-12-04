"""The activity service: the history of searches and visits, and the popular lists built from it."""

from datetime import timedelta

from django.contrib.auth.models import AnonymousUser
from django.db.models import QuerySet
from django.utils import timezone

from apps.activity.constants import KEYWORD_MAX_LENGTH, POPULAR_LIMIT, VISIT_INTERVAL_HOURS
from apps.activity.models import ListingVisit, SearchRecord
from apps.activity.repositories import ListingVisitRepository, SearchRecordRepository
from apps.listings.models import Listing
from apps.listings.repositories import ListingRepository
from apps.users.models import User


class ActivityService:
    """History rules: what is recorded and what the popular lists show; it knows nothing about HTTP.

    Every write goes through the service, which calls full_clean() before save().
    """

    def __init__(self, search_repository: SearchRecordRepository | None = None,
                 visit_repository: ListingVisitRepository | None = None,
                 listing_repository: ListingRepository | None = None) -> None:
        # The repositories are passed in from outside: a test can substitute its own.
        self.search_repository = search_repository or SearchRecordRepository()
        self.visit_repository = visit_repository or ListingVisitRepository()
        self.listing_repository = listing_repository or ListingRepository()

    def record_search(self, user: User | AnonymousUser, search: str, page: int) -> None:
        """Record the search of a logged-in user on the first page: spaces squeezed, lower case, cut to the limit."""
        # The second page is the same search: recording it would only add rows, the popular words count people.
        keyword = " ".join(search.split()).lower()[:KEYWORD_MAX_LENGTH]
        if not user.is_authenticated or page != 1 or not keyword:
            return
        record = SearchRecord(keyword=keyword, user=user)
        record.full_clean()
        self.search_repository.create(record)

    def record_visit(self, user: User | AnonymousUser, listing: Listing) -> None:
        """Record a visit by a logged-in user who is not the owner (ListingVisit.counts()), once in the interval."""
        if not ListingVisit.counts(user, listing):
            return
        # Two requests at the same moment may both be recorded: views_count counts people, not rows.
        if self.visit_repository.exists_since(user, listing, timezone.now() - timedelta(hours=VISIT_INTERVAL_HOURS)):
            return
        visit = ListingVisit(listing=listing, user=user)
        visit.full_clean()
        self.visit_repository.create(visit)

    def popular_searches(self) -> QuerySet[SearchRecord, dict[str, object]]:
        """Return the POPULAR_LIMIT keywords searched by the most people as {"keyword", "count"}."""
        return self.search_repository.top_keywords(POPULAR_LIMIT)

    def popular_listings(self) -> QuerySet[Listing]:
        """Return the POPULAR_LIMIT public listings visited by the most people."""
        return self.listing_repository.most_viewed(POPULAR_LIMIT)
