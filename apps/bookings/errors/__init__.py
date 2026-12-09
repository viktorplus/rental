"""Errors of the bookings app: the services raise them, the common handler turns them into a response."""

from django.utils.translation import gettext_lazy as _

from apps.common.errors import ConflictError, DomainError, ForbiddenError, NotFoundError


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


class InvalidStatusTransitionError(ConflictError):
    """The action does not fit the booking status: the move is not in Booking.ALLOWED_TRANSITIONS."""

    code = "invalid_status_transition"
    detail = _("This action does not fit the booking status.")


class BookingExpiredError(ConflictError):
    """The answer time or the check-in day of the request has passed: it can no longer be confirmed."""

    code = "booking_expired"
    detail = _("This request waits for an answer no longer: its answer time or its check-in day has passed.")


class CancellationDeadlineError(ConflictError):
    """It is too late to cancel: a tenant's deadline before check-in has passed, or a landlord's check-in day."""

    code = "cancellation_deadline_passed"
    detail = _("It is too late to cancel this booking.")


class CancellationReasonRequiredError(DomainError):
    """A landlord cancels a booking without a reason: the data itself is wrong, so 400."""

    code = "cancellation_reason_required"
    detail = _("A landlord must give a reason to cancel a booking.")


class NotYourBookingError(ForbiddenError):
    """The booking belongs to another tenant: only its own tenant may act on it."""

    code = "not_your_booking"
    detail = _("This booking belongs to another tenant.")
