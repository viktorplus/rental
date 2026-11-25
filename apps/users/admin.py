from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.listings.models import Listing
from apps.users.constants import LANDLORD_GROUP

User = get_user_model()


class AwaitingVerificationFilter(admin.SimpleListFilter):
    title = "проверка владельца"
    parameter_name = "verification"
    def lookups(self, request, model_admin):
        return [("pending", "ждут проверки")]
    def queryset(self, request, queryset):
        if self.value() != "pending":
            return queryset
        has_listing = Exists(Listing.objects.filter(owner=OuterRef("pk")))
        return queryset.filter(groups__name=LANDLORD_GROUP, landlord_verified_at__isnull=True).filter(has_listing)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff", "is_active")
    list_filter = (AwaitingVerificationFilter, "is_staff", "is_superuser", "is_active", "groups")
    search_fields = ("email", "first_name", "last_name")
    readonly_fields = ("last_login", "created_at", "updated_at")
    actions = ("verify_landlords",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Личные данные", {"fields": ("first_name", "last_name")}),
        ("Права", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Проверка владельца", {"fields": ("landlord_verified_at",)}),
        ("Даты", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "first_name", "password1", "password2")}),
    )

    @admin.action(description="Верифицировать владельца", permissions=["change"])
    def verify_landlords(self, request, queryset):
        count = queryset.filter(landlord_verified_at__isnull=True).update(landlord_verified_at=timezone.now())
        self.message_user(request, f"Верифицировано владельцев: {count}", messages.SUCCESS)
