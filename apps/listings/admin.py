"""Admin of places, addresses and listings."""

from django.contrib import admin, messages
from django.contrib.admin.actions import delete_selected as django_delete_selected
from django.db import transaction
from django.db.models import OuterRef, QuerySet, Subquery
from django.db.models.functions import Coalesce
from django.forms import ModelForm
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString
from django.utils.translation import gettext_lazy as _

from apps.activity.models import ListingVisit
from apps.common.admin import ChangeHistoryAdmin, SoftDeleteAdmin
from apps.common.repositories import count_people
from apps.listings.constants import GEOCODED_ADDRESS_FIELDS
from apps.listings.errors import ListingHasBookingsError
from apps.listings.models import Address, City, District, Land, Listing, ListingPhoto, ListingTranslation
from apps.listings.services import ListingPhotoService, ListingService, ListingTranslationService
from apps.listings.services.geocoding import geocode_after_commit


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
    # Only the geocoder writes the coordinates.
    readonly_fields = Address.GUARDED_FIELDS

    def get_queryset(self, request: HttpRequest) -> QuerySet[Address]:
        """Apply list_select_related itself: with select_related already set the admin does not add its own."""
        return super().get_queryset(request).select_related(*self.list_select_related)

    def save_model(self, request: HttpRequest, obj: Address, form: ModelForm, change: bool) -> None:
        """Save the address; a new one, or a new street, house, postal code or city, is looked up again.

        The old coordinates are dropped at once: they belong to the old place, even if the new one is not found.
        """
        moved = not change or bool(set(GEOCODED_ADDRESS_FIELDS) & set(form.changed_data))
        if moved:
            obj.latitude = obj.longitude = None
        super().save_model(request, obj, form, change)
        if moved:
            geocode_after_commit(obj)


class ShownAndDeletedOnly:
    """Photos and translations come only through the API with its rules: the admin shows them and deletes one."""

    def has_add_permission(self, request: HttpRequest, obj: Listing | None = None) -> bool:
        """Nobody adds one here: the number of photos, their positions and the file checks belong to the service."""
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        """Nobody changes one here either."""
        return False


@admin.display(description=_("image"))
def thumbnail(photo: ListingPhoto) -> SafeString:
    """A small picture of the photo."""
    return format_html('<img src="{}" alt="" height="80">', photo.image.url)


class ListingPhotoInline(ShownAndDeletedOnly, admin.TabularInline):
    """The photos on the listing page; the "view" link opens the photo page with its "delete" button."""

    model = ListingPhoto
    fields = (thumbnail, "position")
    readonly_fields = fields
    extra = 0
    # A photo is deleted on its own page: there the service deletes the file after the commit.
    can_delete = False
    show_change_link = True


class ListingTranslationInline(ShownAndDeletedOnly, admin.TabularInline):
    """The translations on the listing page; the "view" link opens the translation page with its "delete" button."""

    model = ListingTranslation
    fields = ("language", "title", "is_machine")
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True


@admin.register(ListingPhoto)
class ListingPhotoAdmin(ShownAndDeletedOnly, admin.ModelAdmin):
    """Photos: viewed and deleted one by one through ListingPhotoService, never added or changed here."""

    list_display = ("__str__", thumbnail, "listing", "position")
    list_select_related = ("listing",)
    fields = ("listing", thumbnail, "position")
    readonly_fields = fields

    def delete_model(self, request: HttpRequest, obj: ListingPhoto) -> None:
        """Delete the photo through the service: its file goes after the commit."""
        ListingPhotoService().delete_photo(obj.listing, obj.pk)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[ListingPhoto]) -> None:
        """Delete the selected photos one by one through the service, all of them or none."""
        with transaction.atomic():
            for photo in queryset:
                self.delete_model(request, photo)


@admin.register(ListingTranslation)
class ListingTranslationAdmin(ShownAndDeletedOnly, admin.ModelAdmin):
    """Translations: viewed and deleted one by one through ListingTranslationService, never added or changed here."""

    list_display = ("listing", "language", "title", "is_machine")
    list_filter = ("language", "is_machine")
    list_select_related = ("listing",)

    def delete_model(self, request: HttpRequest, obj: ListingTranslation) -> None:
        """Delete the translation through the service."""
        ListingTranslationService().delete_translation(obj.listing, obj.language)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[ListingTranslation]) -> None:
        """Delete the selected translations one by one through the service, all of them or none."""
        with transaction.atomic():
            for translation in queryset:
                self.delete_model(request, translation)


@admin.register(Listing)
class ListingAdmin(SoftDeleteAdmin):
    """Listings: deleted ones are visible too and come back with the "restore" action (the admin only)."""

    list_display = ("title", "views_count", "owner", "address", "price", "rooms", "max_guests", "housing_type",
                    "is_active", "is_deleted")
    list_filter = ("is_active", "housing_type", ("deleted_at", admin.EmptyFieldListFilter), "address__city__land")
    search_fields = ("title", "owner__email", "address__street", "address__house_number", "address__apartment",
                     "address__city__name")
    list_select_related = ("owner", "address__city")
    autocomplete_fields = ("owner", "address")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    inlines = [ListingPhotoInline, ListingTranslationInline]
    restore_conflict_message = _("Not restored: a live listing at this address already exists")
    # Django's own "delete selected" is replaced by delete_selected() below: the same page, plus the service refusal.
    actions = [*SoftDeleteAdmin.actions, "delete_selected"]

    def get_queryset(self, request: HttpRequest) -> QuerySet[Listing]:
        """Add views_count: the number of people who opened the listing, counted as in the API."""
        people = (ListingVisit.objects.filter(listing=OuterRef("pk")).order_by()
                  .values("listing").annotate(people=count_people("user")).values("people"))
        return super().get_queryset(request).annotate(views_count=Coalesce(Subquery(people), 0))

    @admin.display(description=_("views"), ordering="views_count")
    def views_count(self, obj: Listing) -> int:
        """The "views" column; a click on its title sorts the list."""
        return obj.views_count

    def save_model(self, request: HttpRequest, obj: Listing, form: ModelForm, change: bool) -> None:
        """Save as Django does; a hidden listing loses its waiting requests, as through the API."""
        # The admin page saves inside its own transaction: the listing and the rejections are kept or lost together.
        super().save_model(request, obj, form, change)
        ListingService().reject_waiting_requests(obj)

    def delete_view(self, request: HttpRequest, object_id: str, extra_context: dict | None = None) -> HttpResponse:
        """Delete as Django does; a listing with bookings ahead stays, with the message the API gives."""
        try:
            return super().delete_view(request, object_id, extra_context)
        except ListingHasBookingsError as error:
            self.message_user(request, error.detail, messages.ERROR)
            return HttpResponseRedirect(reverse("admin:listings_listing_change", args=[object_id]))

    @admin.action(description=django_delete_selected.short_description, permissions=["delete"])
    def delete_selected(self, request: HttpRequest, queryset: QuerySet[Listing]) -> HttpResponse | None:
        """Django's "delete selected" through delete_queryset(); with bookings ahead nothing is deleted."""
        try:
            with transaction.atomic():
                return django_delete_selected(self, request, queryset)
        except ListingHasBookingsError as error:
            self.message_user(request, error.detail, messages.ERROR)
            return None

    def delete_model(self, request: HttpRequest, obj: Listing) -> None:
        """Delete the listing through ListingService: the admin keeps the deletion rules of the API."""
        ListingService().delete_listing(obj)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Listing]) -> None:
        """Delete the selected listings one by one through ListingService, all of them or none."""
        with transaction.atomic():
            for listing in queryset:
                ListingService().delete_listing(listing)
