from django.contrib import admin

from apps.bookings.models import Booking


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("listing", "tenant", "start_date", "end_date", "status", "total_price")
    list_filter = ("status", "start_date")
    search_fields = ("listing__title", "tenant__email")
    list_select_related = ("listing", "tenant")
    autocomplete_fields = ("listing", "tenant")
    date_hierarchy = "start_date"
    readonly_fields = ("cancelled_at", "created_at", "updated_at")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("listing")

    def has_delete_permission(self, request, obj=None):
        return False
