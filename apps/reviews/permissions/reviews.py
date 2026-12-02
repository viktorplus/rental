"""Permissions of reviews: who may write a review and who may change one."""

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.reviews.models import Review
from apps.users.permissions import HasModelPermission


class CanReview(HasModelPermission):
    """A tenant: the tenant group has the permission to add a review (users.0003 data migration)."""

    permission = "reviews.add_review"
    message = _("Only a tenant can do this.")


class IsReviewAuthor(BasePermission):
    """Let in only the author of the review: the tenant of its booking; anyone else gets 403."""

    message = _("Only the author of this review can do this.")
    # DRF puts this code into the 403 answer instead of permission_denied.
    code = "not_your_review"

    def has_object_permission(self, request: Request, view: APIView, obj: Review) -> bool:
        """Answer whether the user is the tenant of the reviewed booking."""
        # obj.booking comes with the review (select_related in the repository): no extra query here.
        return obj.booking.tenant_id == request.user.pk
