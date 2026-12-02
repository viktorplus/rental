"""Object permissions of listings: may this user do this with this listing."""

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.listings.models import Listing


class IsListingOwner(BasePermission):
    """Let in only the owner of the listing; another landlord gets 403 permission_denied.

    The view checks it in get_object(), after the service has found the listing among those the user may see:
    another landlord's hidden listing is 404 before this check, a public one reaches it and gets 403.
    """

    message = _("Only the owner of the listing can do this.")

    def has_object_permission(self, request: Request, view: APIView, obj: Listing) -> bool:
        """Answer whether the user who made the request owns the listing."""
        return obj.is_owned_by(request.user.pk)
