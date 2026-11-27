from django.contrib import admin, messages
from django.db import IntegrityError, transaction

from apps.listings.models import Address, City, District, Land, Listing


@admin.register(Land)
class LandAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ("name", "land")
    list_filter = ("land",)
    search_fields = ("name",)
    list_select_related = ("land",)


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ("name", "city")
    list_filter = ("city__land",)
    search_fields = ("name", "city__name")
    list_select_related = ("city",)
    autocomplete_fields = ("city",)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("city")


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ("street", "house_number", "apartment", "postal_code", "city", "district")
    list_filter = ("city__land",)
    search_fields = ("street", "postal_code", "city__name")
    list_select_related = ("city", "district")
    autocomplete_fields = ("city", "district")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("city")

@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "address", "price", "rooms", "housing_type", "is_active", "is_deleted")
    list_filter = ("is_active", "housing_type", ("deleted_at", admin.EmptyFieldListFilter), "address__city__land")
    search_fields = ("title", "owner__email", "address__street", "address__city__name")
    list_select_related = ("owner", "address__city")
    autocomplete_fields = ("owner", "address")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    actions = ["restore"]

    def get_queryset(self, request):
        return Listing.all_objects.all()

    @admin.display(boolean=True, description="удалено")
    def is_deleted(self, obj):
        return obj.deleted_at is not None

    def get_deleted_objects(self, objs, request):
        return [str(obj) for obj in objs], {Listing._meta.verbose_name_plural: len(objs)}, set(), []

    @admin.action(description="Восстановить выбранные (отменить удаление)", permissions=["change"])
    def restore(self, request, queryset):
        try:
            with transaction.atomic():
                count = queryset.restore()
        except IntegrityError:
            self.message_user(request, "Не восстановлено: по этому адресу уже есть живое объявление", messages.ERROR)
            return
        self.message_user(request, f"Восстановлено: {count}", messages.SUCCESS)
