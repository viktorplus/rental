"""Object permissions of bookings: may this user do this with this booking."""

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.bookings.models import Booking


class IsBookingParty(BasePermission):
    """Let in the two sides of the booking: its tenant and the owner of its listing; anyone else gets 403."""

    message = _("Only the tenant and the landlord of this booking can do this.")
    # DRF puts this code into the 403 answer instead of permission_denied.
    code = "not_your_booking"

    def has_object_permission(self, request: Request, view: APIView, obj: Booking) -> bool:
        """Answer whether the user is the tenant of the booking or the owner of its listing."""
        # obj.listing comes with the booking (select_related in the repository): no extra query here.
        return request.user.pk == obj.tenant_id or obj.listing.is_owned_by(request.user.pk)


class IsBookingLandlord(BasePermission):
    """Let in only the owner of the booking's listing: he answers the request; anyone else gets 403."""

    message = _("Only the landlord of this booking can do this.")
    code = "not_your_booking"

    def has_object_permission(self, request: Request, view: APIView, obj: Booking) -> bool:
        """Answer whether the user owns the listing of the booking."""
        return obj.listing.is_owned_by(request.user.pk)
