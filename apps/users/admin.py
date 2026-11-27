"""Admin of users."""

from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.db.models import Exists, OuterRef, QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.listings.models import Listing
from apps.users.constants import LANDLORD_GROUP

User = get_user_model()


class AwaitingVerificationFilter(admin.SimpleListFilter):
    """The "awaiting verification" filter: landlords who have a listing but no verification mark yet."""

    title = _("landlord verification")
    parameter_name = "verification"

    def lookups(self, request: HttpRequest, model_admin: admin.ModelAdmin) -> list[tuple[str, str]]:
        """The only item of the filter."""
        return [("pending", _("awaiting verification"))]

    def queryset(self, request: HttpRequest, queryset: QuerySet) -> QuerySet:
        """Keep landlords without the verification mark who already have a listing."""
        if self.value() != "pending":
            return queryset
        has_listing = Exists(Listing.objects.filter(owner=OuterRef("pk")))
        return queryset.filter(groups__name=LANDLORD_GROUP, landlord_verified_at__isnull=True).filter(has_listing)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """User in the admin: the password is hashed, lists and forms use email instead of username."""

    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff", "is_active")
    list_filter = (AwaitingVerificationFilter, "is_staff", "is_superuser", "is_active", "groups")
    search_fields = ("email", "first_name", "last_name")
    readonly_fields = ("last_login", "created_at", "updated_at")
    actions = ("verify_landlords",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (_("Personal info"), {"fields": ("first_name", "last_name")}),
        (_("Permissions"), {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        (_("Landlord verification"), {"fields": ("landlord_verified_at",)}),
        (_("Important dates"), {"fields": ("last_login", "created_at", "updated_at")}),
    )
    # the "Add user" form
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "first_name", "last_name", "password1", "password2")}),
    )

    @admin.action(description=_("Verify landlord"), permissions=["change"])
    def verify_landlords(self, request: HttpRequest, queryset: QuerySet) -> None:
        """Mark the selected landlords as verified; already verified ones are left alone."""
        count = queryset.filter(landlord_verified_at__isnull=True).update(landlord_verified_at=timezone.now())
        self.message_user(request, _("Landlords verified: %(count)s") % {"count": count}, messages.SUCCESS)
