"""Errors of the users app: the services raise them, the common handler turns them into a response."""

from django.utils.translation import gettext_lazy as _

from apps.common.errors import DomainError


class InvalidTokenError(DomainError):
    """The token of a mail link is broken, made for another purpose, already used or expired: one answer for all."""

    code = "invalid_token"
    detail = _("The link is invalid or has expired.")
