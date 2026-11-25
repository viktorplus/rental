from django.contrib import admin

from apps.activity.models import ListingVisit, SearchRecord


class HistoryAdmin(admin.ModelAdmin):
    """История пишется приложением (шаг 19), в админке её только смотрят: ни добавить, ни изменить."""

    list_filter = ("created_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(SearchRecord)
class SearchRecordAdmin(HistoryAdmin):
    list_display = ("keyword", "user", "created_at")
    search_fields = ("keyword", "user__email")
    list_select_related = ("user",)


@admin.register(ListingVisit)
class ListingVisitAdmin(HistoryAdmin):
    list_display = ("listing", "user", "created_at")
    search_fields = ("listing__title", "user__email")
    list_select_related = ("listing", "user")