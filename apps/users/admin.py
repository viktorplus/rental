"""Admin of users."""

from typing import Any

from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.db import transaction
from django.db.models import Exists, OuterRef, QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.admin import ChangeHistoryAdmin
from apps.listings.models import Listing
from apps.users.models import landlords

User = get_user_model()


def unverified_landlords(queryset: QuerySet) -> QuerySet:
    """Keep the landlords of the queryset who have no verification mark yet: the rule of the filter and the action."""
    return landlords(queryset).filter(landlord_verified_at__isnull=True)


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
        return unverified_landlords(queryset).filter(has_listing)


@admin.register(User)
class UserAdmin(ChangeHistoryAdmin, DjangoUserAdmin):
    """User in the admin: the password is hashed, lists and forms use email instead of username."""

    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff", "is_active")
    list_filter = (AwaitingVerificationFilter, "is_staff", "is_superuser", "is_active", "groups")
    search_fields = ("email", "first_name", "last_name")
    # The verification mark is set only by the "Verify landlord" action, which needs its own right.
    readonly_fields = ("landlord_verified_at", "email_verified_at", "last_login", "created_at", "updated_at")
    actions = ("verify_landlords",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (_("Personal info"), {"fields": ("first_name", "last_name")}),
        (_("Permissions"), {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        (_("Landlord verification"), {"fields": ("landlord_verified_at",)}),
        (_("Important dates"), {"fields": ("email_verified_at", "last_login", "created_at", "updated_at")}),
    )
    # the "Add user" form
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "first_name", "last_name", "password1", "password2")}),
    )

    def save_model(self, request: HttpRequest, obj: User, form: Any, change: bool) -> None:
        """A user added here has the email confirmed: an administrator, not a stranger, wrote it."""
        if not change:
            obj.email_verified_at = timezone.now()
        super().save_model(request, obj, form, change)

    def has_verify_landlord_permission(self, request: HttpRequest) -> bool:
        """The "Verify landlord" action needs its own right: a moderator has it without the right to change users."""
        return request.user.has_perm("users.verify_landlord")

    @admin.action(description=_("Verify landlord"), permissions=["verify_landlord"])
    def verify_landlords(self, request: HttpRequest, queryset: QuerySet) -> None:
        """Mark the selected landlords as verified; other users and already verified landlords are left alone."""
        to_verify = list(unverified_landlords(queryset))
        now = timezone.now()
        # Record by record: save() adds each mark to the history with the user who set it.
        with transaction.atomic():
            for landlord in to_verify:
                landlord.landlord_verified_at = now
                landlord.save(update_fields=["landlord_verified_at", "updated_at"])
        self.message_user(request, _("Landlords verified: %(count)s") % {"count": len(to_verify)},
                          messages.SUCCESS)
