"""OpenAPI helpers shared by the apps: the body of an API error and the error responses of an address."""

from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import OpenApiResponse
from rest_framework import serializers

ERROR_DESCRIPTIONS = {
    400: _("Invalid input or a broken rule of the request; for wrong fields, fields names each of them."),
    401: _("No token where login is needed, or the sent token is wrong or expired: a broken token is 401 on an "
           "open address too."),
    403: _("The role or the right to this object is missing."),
    404: _("There is no such object, or this user may not see it."),
    409: _("The request conflicts with the state of the data; code tells which rule."),
    429: _("Too many attempts in a minute."),
    503: _("The database is unavailable."),
}


class ApiErrorSerializer(serializers.Serializer):
    """The body of every API error: a text, a code for programs and, for wrong fields, the errors per field."""

    detail = serializers.CharField(help_text=_("A text for a person; it may be translated or rewritten."))
    code = serializers.CharField(help_text=_("A stable code for programs, for example not_authenticated."))
    fields = serializers.DictField(child=serializers.ListField(child=serializers.CharField()), required=False,
                                   help_text=_("Only for wrong fields: the field name and its error texts."))


def error_responses(*statuses: int) -> dict[int, OpenApiResponse]:
    """Return the schema responses for the error statuses an address gives, all with the ApiError body.

    429 is always among them: every address has a request limit (DEFAULT_THROTTLE_CLASSES).
    """
    return {status: OpenApiResponse(ApiErrorSerializer, description=ERROR_DESCRIPTIONS[status])
            for status in sorted({*statuses, 429})}
