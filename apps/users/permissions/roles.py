"""Role permissions: a role is a group, and a group is checked by a model permission it was given."""

from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.users.constants import LANDLORD_PERMISSION, TENANT_PERMISSION


class HasModelPermission(BasePermission):
    """Let in a user who has the model permission named in the permission attribute.

    The groups got their permissions in the users.0003 data migration: landlord - add, change and delete a listing,
    tenant - add a booking and a review. has_perm answers False to an anonymous or inactive user and True to an active
    superuser; a person in both groups has both roles.
    """

    # "app.codename", for example "listings.add_listing"; every subclass sets its own.
    permission: str = ""

    def has_permission(self, request: Request, view: APIView | None) -> bool:
        """Answer whether the user who made the request has the permission."""
        if not self.permission:
            raise ImproperlyConfigured(f"{type(self).__name__} must set the permission attribute.")
        return bool(request.user and request.user.has_perm(self.permission))


class IsLandlord(HasModelPermission):
    """A landlord: may add listings."""

    permission = LANDLORD_PERMISSION
    message = _("Only a landlord can do this.")


class IsTenant(HasModelPermission):
    """A tenant: may add bookings."""

    permission = TENANT_PERMISSION
    message = _("Only a tenant can do this.")
