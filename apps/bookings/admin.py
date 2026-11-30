"""Admin of bookings."""

from decimal import Decimal

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import Booking
from apps.common.admin import ChangeHistoryAdmin


@admin.register(Booking)
class BookingAdmin(ChangeHistoryAdmin):
    """Bookings are only viewed here: the status changes through the API, where the booking rules are checked."""

    list_display = ("listing", "tenant", "start_date", "end_date", "status", "price_per_night", "total_price")
    list_filter = ("status", "start_date")
    search_fields = ("listing__title", "tenant__email")
    list_select_related = ("listing", "tenant")
    autocomplete_fields = ("listing", "tenant")
    date_hierarchy = "start_date"
    readonly_fields = ("cancelled_at", "created_at", "updated_at")

    def get_queryset(self, request: HttpRequest) -> QuerySet[Booking]:
        """Apply list_select_related itself: with select_related already set the admin does not add its own."""
        return super().get_queryset(request).select_related(*self.list_select_related)

    @admin.display(description=_("total price, EUR"))
    def total_price(self, obj: Booking) -> Decimal | None:
        """The sum column: the model property counts it from the night price and the nights."""
        return obj.total_price

    def has_add_permission(self, request: HttpRequest) -> bool:
        """A booking is made by a tenant through the API, not by hand."""
        return False

    def has_change_permission(self, request: HttpRequest, obj: Booking | None = None) -> bool:
        """A booking is not changed by hand: its status goes through the API along the transition table."""
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Booking | None = None) -> bool:
        """A booking cannot be deleted: it is cancelled, not erased."""
        return False
