"""Errors of the listings app: the services raise them, the common handler turns them into a response."""

from django.utils.translation import gettext_lazy as _

from apps.common.errors import ConflictError, NotFoundError


class ListingNotFoundError(NotFoundError):
    """The listing does not exist, is deleted or is not public: the client gets one and the same 404."""

    code = "listing_not_found"
    detail = _("Listing not found.")


class AddressTakenError(ConflictError):
    """A live listing already stands at this address: one address, one live listing."""

    code = "address_taken"
    detail = _("A live listing at this address already exists.")


class ListingHasBookingsError(ConflictError):
    """The listing still has bookings ahead: a confirmed stay that has not ended or a request still waiting."""

    code = "listing_has_bookings"
    detail = _("The listing has upcoming bookings and cannot be deleted.")


class PhotoNotFoundError(NotFoundError):
    """The listing has no photo with this pk: an unknown one or a photo of another listing."""

    code = "photo_not_found"
    detail = _("Photo not found.")


class TranslationNotFoundError(NotFoundError):
    """The listing has no translation into this language."""

    code = "translation_not_found"
    detail = _("The listing has no translation into this language.")
