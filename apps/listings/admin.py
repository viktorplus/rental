"""Admin of places, addresses and listings."""

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from apps.common.admin import ChangeHistoryAdmin, SoftDeleteAdmin
from apps.listings.models import Address, City, District, Land, Listing


@admin.register(Land)
class LandAdmin(ChangeHistoryAdmin):
    """Lands: list and search by name."""

    list_display = ("name",)
    search_fields = ("name",)


@admin.register(City)
class CityAdmin(ChangeHistoryAdmin):
    """Cities: filter by land, the land comes in the same query."""

    list_display = ("name", "land")
    list_filter = ("land",)
    search_fields = ("name",)
    list_select_related = ("land",)


@admin.register(District)
class DistrictAdmin(ChangeHistoryAdmin):
    """Districts: the city is picked by search, not from a list of thousands of rows."""

    list_display = ("name", "city")
    list_filter = ("city__land",)
    search_fields = ("name", "city__name")
    list_select_related = ("city",)
    autocomplete_fields = ("city",)

    def get_queryset(self, request: HttpRequest) -> QuerySet[District]:
        """Apply list_select_related itself: with select_related already set the admin does not add its own."""
        return super().get_queryset(request).select_related(*self.list_select_related)


@admin.register(Address)
class AddressAdmin(ChangeHistoryAdmin):
    """Addresses: the apartment is in the list, the city and district are picked by search."""

    list_display = ("street", "house_number", "apartment", "postal_code", "city", "district")
    list_filter = ("city__land",)
    search_fields = ("street", "house_number", "apartment", "postal_code", "city__name")
    list_select_related = ("city", "district__city")
    autocomplete_fields = ("city", "district")

    def get_queryset(self, request: HttpRequest) -> QuerySet[Address]:
        """Apply list_select_related itself: with select_related already set the admin does not add its own."""
        return super().get_queryset(request).select_related(*self.list_select_related)


@admin.register(Listing)
class ListingAdmin(SoftDeleteAdmin):
    """Listings: deleted ones are visible too and come back with the "restore" action (the admin only)."""

    list_display = ("title", "owner", "address", "price", "rooms", "max_guests", "housing_type", "is_active",
                    "is_deleted")
    list_filter = ("is_active", "housing_type", ("deleted_at", admin.EmptyFieldListFilter), "address__city__land")
    search_fields = ("title", "owner__email", "address__street", "address__house_number", "address__apartment",
                     "address__city__name")
    list_select_related = ("owner", "address__city")
    autocomplete_fields = ("owner", "address")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    restore_conflict_message = _("Not restored: a live listing at this address already exists")
