"""The health/ address: it shows that the server is running and the database responds."""

from django.db import connection
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from apps.common.schema import error_responses


# description is the text for API clients in Swagger (without it the docstring, written for developers, goes there);
# responses describes the body, because a function view has no serializer to take it from.
@extend_schema(
    summary=_("Check the server"),
    description=_("Reports that the server is running and the database responds."),
    responses={
        200: inline_serializer(
            name="Health",
            fields={"status": serializers.CharField(), "database": serializers.CharField()},
        ),
        **error_responses(401, 503),
    },
)
@api_view(["GET"])
@permission_classes([AllowAny])
def health(request: Request) -> Response:
    """Make one database query and answer 200; if the database is down, the common error handler answers 503."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return Response({"status": "ok", "database": "ok"})
