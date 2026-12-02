"""Errors of the bookings app: the services raise them, the common handler turns them into a response."""

from django.utils.translation import gettext_lazy as _

from apps.common.errors import ConflictError, ForbiddenError, NotFoundError


class BookingNotFoundError(NotFoundError):
    """There is no booking with this pk."""

    code = "booking_not_found"
    detail = _("Booking not found.")


class OwnListingError(ForbiddenError):
    """A landlord who is also a tenant tries to book their own listing."""

    code = "own_listing"
    detail = _("You cannot book your own listing.")


class PendingLimitError(ConflictError):
    """The tenant already has the largest allowed number of requests waiting for an answer."""

    code = "pending_limit_reached"
    detail = _("You already have the maximum number of pending bookings.")


class DatesUnavailableError(ConflictError):
    """Another booking that holds the listing overlaps these dates."""

    code = "dates_unavailable"
    detail = _("The listing is already booked for these dates.")
