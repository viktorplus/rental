"""Tests of the common error handler: any API error comes in one shape with the keys detail, code and fields."""

import uuid
from collections.abc import Callable
from typing import Any
from unittest import mock

from django.conf import settings
from django.core.exceptions import NON_FIELD_ERRORS, PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import OperationalError, connections
from django.http import Http404
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import path
from rest_framework import serializers
from rest_framework.authentication import BasicAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIClient

from apps.common.errors import ConflictError, DomainError, NotFoundError
from apps.listings.models import Land
from apps.users.models import User

# What the test view raises by the name in the address: one error for every branch of the handler.
ERRORS: dict[str, Callable[[], Exception]] = {
    "validation": lambda: ValidationError("Dates overlap."),
    # Django model rules (full_clean() in a service): with field names, without them, and the full_clean() form
    # of an error without a field.
    "model-fields": lambda: DjangoValidationError({"end_date": ["Check-out must be after check-in."]}),
    "model-rule": lambda: DjangoValidationError("Listing is not available."),
    "model-all": lambda: DjangoValidationError({NON_FIELD_ERRORS: ["Listing is not available."]}),
    "http404": Http404,
    "forbidden": PermissionDenied,
    "token": lambda: AuthenticationFailed(
        {"detail": "Token is invalid", "code": "token_not_valid", "messages": [{"message": "Token is expired"}]},
    ),
    "domain": DomainError,
    "not-found": NotFoundError,
    "conflict": ConflictError,
    "dates": lambda: ConflictError("Dates are already booked.", code="dates_unavailable"),
    "database": lambda: OperationalError("server has gone away"),
    "bug": lambda: RuntimeError("boom"),
}


class PriceSerializer(serializers.Serializer):
    """A form with one field and one rule for the whole form."""

    price = serializers.IntegerField(min_value=1)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Reject the price 13 with an error that does not belong to one field."""
        if attrs["price"] == 13:
            raise serializers.ValidationError("Unlucky price.")
        return attrs


@api_view(["POST"])
@permission_classes([AllowAny])
def price(request: Request) -> Response:
    """Check the request body with the serializer."""
    PriceSerializer(data=request.data).is_valid(raise_exception=True)
    return Response({"saved": True})


@api_view(["GET"])
@authentication_classes([BasicAuthentication])
@permission_classes([AllowAny])
def fail(request: Request, name: str) -> Response:
    """Raise the error with this name from the ERRORS dictionary."""
    raise ERRORS[name]()


@api_view(["POST"])
@permission_classes([AllowAny])
def write_then_fail(request: Request, name: str) -> Response:
    """Write to the database first, then raise an error: the record must not stay."""
    Land.objects.create(name="Atlantis")
    raise ERRORS[name]()


@api_view(["GET"])
@authentication_classes([BasicAuthentication])
@permission_classes([IsAdminUser])
def staff_only(request: Request) -> Response:
    """Answer only a staff member."""
    return Response({"staff": True})


urlpatterns = [
    path("price/", price),
    path("fail/<str:name>/", fail),
    path("write/<str:name>/", write_then_fail),
    path("staff/", staff_only),
]


@override_settings(ROOT_URLCONF=__name__)
class ErrorFormTests(SimpleTestCase):
    """Every row of the response shape table: status, text, code and fields."""

    client_class = APIClient

    def assert_error(self, response: Any, status: int, body: dict[str, Any]) -> None:
        """Compare the status and the whole response body."""
        self.assertEqual((response.status_code, response.json()), (status, body))

    def test_field_error_lists_fields(self) -> None:
        """A wrong field: 400, code invalid, the error text lies in fields under the field name."""
        self.assert_error(self.client.post("/price/", {"price": 0}, format="json"), 400, {
            "detail": "Invalid input.",
            "code": "invalid",
            "fields": {"price": ["Ensure this value is greater than or equal to 1."]},
        })

    def test_missing_field_is_field_error_too(self) -> None:
        """A missing required field comes in the same shape."""
        self.assert_error(self.client.post("/price/", {}, format="json"), 400, {
            "detail": "Invalid input.", "code": "invalid", "fields": {"price": ["This field is required."]},
        })

    def test_non_field_error_goes_to_fields_too(self) -> None:
        """A non-field error lies in fields under non_field_errors, from a serializer and raised directly."""
        self.assert_error(self.client.post("/price/", {"price": 13}, format="json"), 400, {
            "detail": "Invalid input.", "code": "invalid", "fields": {"non_field_errors": ["Unlucky price."]},
        })
        self.assert_error(self.client.get("/fail/validation/"), 400, {
            "detail": "Invalid input.", "code": "invalid", "fields": {"non_field_errors": ["Dates overlap."]},
        })

    def test_model_error_lists_fields(self) -> None:
        """A Django model rule broken in a service: 400, code invalid, the texts under the field names."""
        self.assert_error(self.client.get("/fail/model-fields/"), 400, {
            "detail": "Invalid input.", "code": "invalid",
            "fields": {"end_date": ["Check-out must be after check-in."]},
        })

    def test_model_error_without_field_goes_to_non_field_errors(self) -> None:
        """A Django model error without a field lies under non_field_errors, as a serializer error does."""
        for name in ("model-rule", "model-all"):
            with self.subTest(name=name):
                self.assert_error(self.client.get(f"/fail/{name}/"), 400, {
                    "detail": "Invalid input.", "code": "invalid",
                    "fields": {"non_field_errors": ["Listing is not available."]},
                })

    def test_broken_json_is_parse_error_without_fields(self) -> None:
        """A body that does not parse as JSON: 400 with the code parse_error and without fields."""
        response = self.client.post("/price/", "{price", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "parse_error")
        self.assertEqual(set(response.json()), {"detail", "code"})

    def test_anonymous_gets_401_with_code(self) -> None:
        """Without login: 401, code not_authenticated, the WWW-Authenticate header is in place."""
        response = self.client.get("/staff/")
        self.assert_error(response, 401, {
            "detail": "Authentication credentials were not provided.", "code": "not_authenticated",
        })
        self.assertIn("WWW-Authenticate", response.headers)

    def test_user_without_permission_gets_403_with_code(self) -> None:
        """Logged in without the permission: 403 with permission_denied, from DRF and from Django PermissionDenied."""
        forbidden = {"detail": "You do not have permission to perform this action.", "code": "permission_denied"}
        self.client.force_authenticate(User(email="tenant@example.com"))
        self.assert_error(self.client.get("/staff/"), 403, forbidden)
        self.assert_error(self.client.get("/fail/forbidden/"), 403, forbidden)

    def test_http404_gets_404_with_code(self) -> None:
        """Http404 from Django comes as 404 with the code not_found."""
        self.assert_error(self.client.get("/fail/http404/"), 404, {"detail": "Not found.", "code": "not_found"})

    def test_wrong_method_gets_405_with_code(self) -> None:
        """A method the address does not have: 405 with the code method_not_allowed."""
        self.assert_error(self.client.get("/price/"), 405, {
            "detail": 'Method "GET" not allowed.', "code": "method_not_allowed",
        })

    def test_error_with_dictionary_detail_is_flattened(self) -> None:
        """A DRF error whose detail is a dictionary with extra keys comes with detail and code only."""
        self.assert_error(self.client.get("/fail/token/"), 401, {
            "detail": "Token is invalid", "code": "token_not_valid",
        })

    def test_domain_error_brings_its_status_code_and_text(self) -> None:
        """A domain error comes with its own status, code and text and is logged as WARNING."""
        with self.assertLogs("apps.common.errors", "WARNING") as logs:
            response = self.client.get("/fail/dates/")
        self.assert_error(response, 409, {"detail": "Dates are already booked.", "code": "dates_unavailable"})
        self.assertEqual(logs.records[0].levelname, "WARNING")
        self.assertIn("GET /fail/dates/ -> 409 dates_unavailable: Dates are already booked.", logs.output[0])

    def test_domain_error_classes_have_defaults(self) -> None:
        """Every error class has its own default status, code and text."""
        defaults = {
            "domain": (400, {"detail": "Request cannot be processed.", "code": "domain_error"}),
            "not-found": (404, {"detail": "Not found.", "code": "not_found"}),
            "conflict": (409, {"detail": "Request conflicts with the current state.", "code": "conflict"}),
        }
        for name, (status, body) in defaults.items():
            with self.subTest(name=name), self.assertLogs("apps.common.errors", "WARNING"):
                self.assert_error(self.client.get(f"/fail/{name}/"), status, body)

    def test_unexpected_error_gets_json_500_in_any_debug_mode(self) -> None:
        """A failed view: JSON 500 with server_error for any DEBUG, and a log record with the exception."""
        for debug in (False, True):
            with self.subTest(debug=debug), self.settings(DEBUG=debug):
                # Django itself writes a line about every 500 response to django.request: with DEBUG=True it is
                # visible in the console.
                with self.assertLogs("apps.common.errors", "ERROR") as logs, self.assertLogs("django.request", "ERROR"):
                    response = self.client.get("/fail/bug/")
                self.assert_error(response, 500, {"detail": "Internal server error.", "code": "server_error"})
                self.assertIs(logs.records[0].exc_info[0], RuntimeError)
                self.assertIn("GET /fail/bug/ -> 500 server_error", logs.output[0])

    def test_unexpected_error_leaves_traceback_in_log_file(self) -> None:
        """After a failed view the log file has a record with the traceback and the exception text."""
        marker = f"boom-{uuid.uuid4()}"
        with mock.patch.dict(ERRORS, {"bug": lambda: RuntimeError(marker)}), self.assertLogs("django.request", "ERROR"):
            self.client.get("/fail/bug/")
        # manage.py test writes to logs/tests.log (settings.LOG_FILE), so logs/app.log of the server stays as it was.
        record = settings.LOG_FILE.read_text(encoding="utf-8").rpartition("-> 500 server_error")[2]
        self.assertIn("Traceback (most recent call last)", record)
        self.assertIn(f"RuntimeError: {marker}", record)

    def test_too_large_request_gets_400(self) -> None:
        """A body or a number of form fields over the limits of Django: 400 parse_error, nothing in the error log."""
        requests = {
            "body": ({"DATA_UPLOAD_MAX_MEMORY_SIZE": 10}, {"price": "1" * 20}, "json"),
            "form body": ({"DATA_UPLOAD_MAX_MEMORY_SIZE": 10}, "price=" + "1" * 20, None),
            "form fields": ({"DATA_UPLOAD_MAX_NUMBER_FIELDS": 1}, "price=1&price=2&price=3", None),
        }
        for name, (limits, data, data_format) in requests.items():
            kind = {"format": data_format} if data_format else {"content_type": "application/x-www-form-urlencoded"}
            with self.subTest(name), self.settings(**limits), self.assertNoLogs("apps.common.errors", "ERROR"):
                self.assert_error(self.client.post("/price/", data, **kind), 400,
                                  {"detail": "Malformed request.", "code": "parse_error"})

    def test_database_error_gets_503(self) -> None:
        """A database connection error: 503 with the code database_unavailable, and an ERROR log record."""
        with self.assertLogs("apps.common.errors", "ERROR") as logs, self.assertLogs("django.request", "ERROR"):
            response = self.client.get("/fail/database/")
        self.assert_error(response, 503, {"detail": "Database is unavailable.", "code": "database_unavailable"})
        self.assertIn("GET /fail/database/ -> 503 database_unavailable", logs.output[0])

    def test_error_keys_are_always_from_one_set(self) -> None:
        """Every error response has detail and code, and besides them only fields may appear."""
        responses = [self.client.post("/price/", {"price": 0}, format="json"), self.client.get("/price/"),
                     self.client.get("/staff/")]
        with self.assertLogs("apps.common.errors", "WARNING"), self.assertLogs("django.request", "WARNING"):
            responses += [self.client.get(f"/fail/{name}/") for name in ERRORS]
        for response in responses:
            with self.subTest(path=response.request["PATH_INFO"], status=response.status_code):
                self.assertGreaterEqual(response.status_code, 400)
                self.assertLessEqual({"detail", "code"}, set(response.json()))
                self.assertLessEqual(set(response.json()), {"detail", "code", "fields"})


@override_settings(ROOT_URLCONF=__name__)
class ErrorRollbackTests(TestCase):
    """The handler marks the request transaction for rollback, as DRF itself does."""

    def setUp(self) -> None:
        """Turn on ATOMIC_REQUESTS for the test: every request runs in its own transaction."""
        atomic_requests = mock.patch.dict(connections["default"].settings_dict, {"ATOMIC_REQUESTS": True})
        atomic_requests.start()
        self.addCleanup(atomic_requests.stop)

    def test_logged_error_rolls_back_request_transaction(self) -> None:
        """A record written before a domain, database or code error does not stay in the database."""
        for name, status in (("dates", 409), ("database", 503), ("bug", 500)):
            with (self.subTest(name=name), self.assertLogs("apps.common.errors", "WARNING"),
                  self.assertLogs("django.request", "WARNING")):
                response = self.client.post(f"/write/{name}/")
                self.assertEqual(response.status_code, status)
                self.assertFalse(Land.objects.exists())

    def test_validation_error_rolls_back_request_transaction(self) -> None:
        """A record written before a validation error of DRF or of a Django model does not stay either."""
        for name in ("validation", "model-fields"):
            with self.subTest(name=name):
                response = self.client.post(f"/write/{name}/")
                self.assertEqual(response.status_code, 400)
                self.assertFalse(Land.objects.exists())


class ApiNotFoundTests(SimpleTestCase):
    """An unknown address under /api/ never reaches DRF: the last route catches it and answers JSON, not HTML."""

    NOT_FOUND = {"detail": "Not found.", "code": "not_found"}

    def test_unknown_address_gets_json_404_in_any_debug_mode(self) -> None:
        """Any unknown address under /api/ gets JSON 404 with DEBUG=True and with DEBUG=False."""
        for debug in (False, True):
            for url in ("/api/v1/nope/", "/api/v1/nope", "/api/v2/health/", "/api/"):
                with self.subTest(debug=debug, url=url), self.settings(DEBUG=debug):
                    response = self.client.get(url)
                    self.assertEqual((response.status_code, response.json()), (404, self.NOT_FOUND))
                    self.assertEqual(response.headers["Content-Type"], "application/json")

    def test_post_to_unknown_address_gets_json_404_not_csrf_403(self) -> None:
        """A POST to an unknown address also gets 404 and not a CSRF check failure."""
        response = Client(enforce_csrf_checks=True).post("/api/v1/nope/", {"a": 1})
        self.assertEqual((response.status_code, response.json()), (404, self.NOT_FOUND))

    def test_address_without_trailing_slash_gets_hint(self) -> None:
        """A forgotten trailing slash: 404 with a hint of the right address, for any method and without a redirect."""
        hint = {"detail": "Not found. Add a trailing slash: /api/v1/health/", "code": "not_found"}
        for method in ("get", "post"):
            with self.subTest(method=method):
                response = getattr(self.client, method)("/api/v1/health")
                self.assertEqual((response.status_code, response.json()), (404, hint))
