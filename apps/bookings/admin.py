from django.contrib import admin

from apps.bookings.models import Booking


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("listing", "tenant", "start_date", "end_date", "status", "total_price")
    list_filter = ("status", "start_date")
    search_fields = ("listing__title", "tenant__email")
    list_select_related = ("listing", "tenant")
    autocomplete_fields = ("listing", "tenant")
    # навигация по датам заезда над списком: год -> месяц -> день
    date_hierarchy = "start_date"
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        # Брони не удаляются даже из админки: отмена — это статус cancelled, история остаётся
        return False