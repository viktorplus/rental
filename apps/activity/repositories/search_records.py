"""Database queries for search records."""

from django.db.models import Count, QuerySet

from apps.activity.models import SearchRecord


class SearchRecordRepository:
    """Queries for search records: it knows the ORM, but neither HTTP nor the rules of the project."""

    def create(self, record: SearchRecord) -> SearchRecord:
        """Save a new search record."""
        record.save()
        return record

    def top_keywords(self, limit: int) -> QuerySet[SearchRecord, dict[str, object]]:
        """Return the keywords most people searched as {"keyword", "count"}, a tie by the alphabet; at most limit."""
        # GROUP BY keyword: one row per keyword with the number of different people who searched it, so one person
        # repeating a search does not push it up; the search_keyword_idx index helps. A deleted user leaves records
        # with user NULL: they count nobody and are left out, so a keyword with no people left is not listed.
        return (
            SearchRecord.objects.filter(user__isnull=False).values("keyword")
            .annotate(count=Count("user", distinct=True)).order_by("-count", "keyword")[:limit]
        )
