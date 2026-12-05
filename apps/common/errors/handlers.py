"""The common API error handler and the response to an unknown address under /api/."""

import logging
from typing import Any

from django.core.exceptions import NON_FIELD_ERRORS, SuspiciousOperation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import InterfaceError, OperationalError
from django.http import HttpRequest, JsonResponse
from django.urls import resolve
from django.utils.translation import gettext_lazy as _
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.exceptions import ErrorDetail, ParseError, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler, set_rollback

from apps.common.errors import DomainError, NotFoundError

# The "apps.common.errors.handlers" logger inherits the settings of the "apps" logger from settings.LOGGING.
logger = logging.getLogger(__name__)


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    """Turn any view exception into a response of one shape: detail, code, and fields for field errors."""
    if isinstance(exc, SuspiciousOperation):
        # A request over the limits of Django (the size of the body, the number of form fields) is the client's error.
        exc = ParseError()
    if isinstance(exc, Throttled) and exc.wait is not None:
        # DRF puts the seconds into its English sentence before it looks for a translation and finds none.
        text = _("Too many requests. Try again in %(wait)d s.") % {"wait": exc.wait}
        exc.detail = ErrorDetail(text, exc.default_code)
    # DRF errors, and Http404 and PermissionDenied from Django: DRF sets the status, headers and rollback.
    response = exception_handler(exc, context)
    if response is not None:
        if isinstance(exc, ValidationError):
            # The body is a "field: [texts]" dictionary, or just a list of texts if the error has no field name.
            errors = response.data
            fields = errors if isinstance(errors, dict) else {api_settings.NON_FIELD_ERRORS_KEY: errors}
            response.data = {"detail": _("Invalid input."), "code": exc.default_code, "fields": fields}
        else:
            # DRF keeps the error code next to the text; extra keys of libraries do not reach the client.
            detail = response.data["detail"]
            response.data = {"detail": detail, "code": response.data.get("code", detail.code)}
        return response

    request = context["request"]
    if isinstance(exc, DomainError):
        status_code, body = exc.status_code, {"detail": exc.detail, "code": exc.code}
        logger.warning("%s %s -> %s %s: %s", request.method, request.path, status_code, exc.code, exc.detail)
    elif isinstance(exc, DjangoValidationError):
        # A model rule checked by full_clean() in a service: the same 400 shape as a serializer error.
        errors = exc.message_dict if hasattr(exc, "error_dict") else {NON_FIELD_ERRORS: exc.messages}
        fields = {api_settings.NON_FIELD_ERRORS_KEY if name == NON_FIELD_ERRORS else name: texts
                  for name, texts in errors.items()}
        status_code = status.HTTP_400_BAD_REQUEST
        body = {"detail": _("Invalid input."), "code": ValidationError.default_code, "fields": fields}
    elif isinstance(exc, (OperationalError, InterfaceError)):
        status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        body = {"detail": _("Database is unavailable."), "code": "database_unavailable"}
        logger.error("%s %s -> %s %s: %s", request.method, request.path, status_code, body["code"], exc)
    else:
        # A bug in our code: the client gets general words, the traceback goes to logs/app.log.
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        body = {"detail": _("Internal server error."), "code": "server_error"}
        logger.exception("%s %s -> %s %s", request.method, request.path, status_code, body["code"])
    set_rollback()
    return Response(body, status=status_code)


# csrf_exempt: a POST to an unknown address also gets 404 and not a CSRF check failure.
@csrf_exempt
def api_not_found(request: HttpRequest) -> JsonResponse:
    """Answer JSON 404 to an unknown address under /api/; if the trailing slash is missing, suggest the right one."""
    error = NotFoundError()
    detail = error.detail
    # The address with a slash exists if a route other than this one takes it. No redirect: a POST loses its body.
    if not request.path.endswith("/") and resolve(request.path_info + "/").func is not api_not_found:
        detail = _("Not found. Add a trailing slash: %(path)s") % {"path": request.path + "/"}
    return JsonResponse({"detail": detail, "code": error.code}, status=error.status_code)
