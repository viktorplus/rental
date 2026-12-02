"""Database queries for search records."""

from django.db.models import QuerySet

from apps.activity.models import SearchRecord
from apps.common.repositories import count_people


class SearchRecordRepository:
    """Queries for search records: it knows the ORM, but neither HTTP nor the rules of the project."""

    def create(self, record: SearchRecord) -> SearchRecord:
        """Save a new search record."""
        record.save()
        return record

    def top_keywords(self, limit: int) -> QuerySet[SearchRecord, dict[str, object]]:
        """Return the keywords most people searched as {"keyword", "count"}, a tie by the alphabet; at most limit."""
        # GROUP BY keyword: one row per keyword with the number of different people who searched it (count_people),
        # so one person repeating a search does not push it up; the search_keyword_idx index helps. A keyword whose
        # searches were all made by deleted users counts nobody and is not listed.
        return (
            SearchRecord.objects.values("keyword").annotate(count=count_people("user")).filter(count__gt=0)
            .order_by("-count", "keyword")[:limit]
        )
