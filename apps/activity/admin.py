"""Admin of the history: listing visits, their archive and search queries."""

from django.contrib import admin
from django.http import HttpRequest

from apps.activity.models import ListingVisit, ListingVisitArchive, SearchRecord


class HistoryAdmin(admin.ModelAdmin):
    """Base for the history: records are only viewed and deleted, never added or changed."""

    list_filter = ("created_at",)

    def has_add_permission(self, request: HttpRequest) -> bool:
        """The application writes the history; records are not added by hand."""
        return False

    def has_change_permission(self, request: HttpRequest,
                              obj: ListingVisit | ListingVisitArchive | SearchRecord | None = None) -> bool:
        """The history is not changed."""
        return False


@admin.register(SearchRecord)
class SearchRecordAdmin(HistoryAdmin):
    """Search queries."""

    list_display = ("keyword", "user", "created_at")
    search_fields = ("keyword", "user__email")
    list_select_related = ("user",)


@admin.register(ListingVisit)
class ListingVisitAdmin(HistoryAdmin):
    """Listing visits: one row per person and listing."""

    list_display = ("listing", "user", "first_viewed_at", "last_viewed_at")
    list_filter = ("last_viewed_at",)
    search_fields = ("listing__title", "user__email")
    list_select_related = ("listing", "user")


@admin.register(ListingVisitArchive)
class ListingVisitArchiveAdmin(HistoryAdmin):
    """The visits recorded one row per visit before the pairs: only viewed, not even deleted."""

    list_display = ("listing", "user", "created_at")
    search_fields = ("listing__title", "user__email")
    list_select_related = ("listing", "user")

    def has_delete_permission(self, request: HttpRequest, obj: ListingVisitArchive | None = None) -> bool:
        """The archive is kept as it is."""
        return False
