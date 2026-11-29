"""Errors of the listings app: the services raise them, the common handler turns them into a response."""

from django.utils.translation import gettext_lazy as _

from apps.common.errors import NotFoundError


class ListingNotFoundError(NotFoundError):
    """The listing does not exist, is deleted or is not public: the client gets one and the same 404."""

    code = "listing_not_found"
    detail = _("Listing not found.")
