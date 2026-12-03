"""Errors of the reviews app: the service and the input serializer raise them, the common handler answers."""

from django.utils.translation import gettext_lazy as _

from apps.common.errors import ConflictError, NotFoundError


class ReviewNotFoundError(NotFoundError):
    """There is no live review with this pk."""

    detail = _("Review not found.")


class ReviewNotAllowedError(ConflictError):
    """The stay is not over, or the booking is in a status that cannot be reviewed."""

    code = "review_not_allowed"
    detail = _("Only a stay that is over can be reviewed.")


class ReviewWindowClosedError(ConflictError):
    """More days have passed since check-out than the review window allows."""

    code = "review_window_closed"
    detail = _("The review window after check-out is closed.")


class ReviewRemovedError(ConflictError):
    """A moderator has deleted the review of this booking: it takes no new one."""

    code = "review_removed"
    detail = _("A moderator has deleted the review of this stay.")


class ReviewExistsError(ConflictError):
    """The booking already has a live review."""

    code = "review_exists"
    detail = _("This booking already has a review.")


class ReviewEditNotAllowedError(ConflictError):
    """The review was already edited, or a review of the same booking was deleted: the one edit is spent."""

    code = "review_edit_not_allowed"
    detail = _("This review can no longer be edited.")


class ReviewDeleteNotAllowedError(ConflictError):
    """A review of the same booking was already deleted: the one deletion is spent."""

    code = "review_delete_not_allowed"
    detail = _("This review can no longer be deleted.")
