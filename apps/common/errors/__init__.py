"""Domain errors: project code raises them, the common handler turns them into an API response."""

from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _
from rest_framework import status


class DomainError(Exception):
    """The request is understood but cannot be carried out: a subclass sets its own status, code and text."""

    status_code = status.HTTP_400_BAD_REQUEST
    # The client compares the code, not the text: the text may be translated or rewritten.
    code = "domain_error"
    detail: str | Promise = _("Request cannot be processed.")

    def __init__(self, detail: str | Promise | None = None, code: str | None = None) -> None:
        if detail is not None:
            self.detail = detail
        if code is not None:
            self.code = code
        super().__init__(self.detail)


class NotFoundError(DomainError):
    """The object does not exist or this user may not see it."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"
    detail = _("Not found.")


class ConflictError(DomainError):
    """The data is valid but conflicts with what already exists: a taken email, taken dates."""

    status_code = status.HTTP_409_CONFLICT
    code = "conflict"
    detail = _("Request conflicts with the current state.")


class ForbiddenError(DomainError):
    """The user is logged in but may not do this; a subclass names the reason with its own code."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "permission_denied"
    detail = _("You do not have permission to perform this action.")
