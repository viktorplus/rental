"""Tests of the health/ address: the server is alive, the database responds or is down."""

from unittest import mock

from django.db import OperationalError, connections
from django.test import TestCase
from django.urls import reverse


class HealthTests(TestCase):
    """The first API address: open to everyone and honest about the database."""

    def test_health_is_served_under_api_v1(self) -> None:
        """The health route name leads to an address under /api/v1/."""
        self.assertEqual(reverse("health"), "/api/v1/health/")

    def test_health_reports_server_and_database(self) -> None:
        """Without login the answer is 200 with two keys: the server and the database are fine."""
        response = self.client.get("/api/v1/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "ok"})

    def test_health_answers_503_when_database_is_down(self) -> None:
        """If the database does not respond, the answer is 503 in the common error shape and an ERROR log record."""
        database_down = mock.patch.object(connections["default"], "cursor", side_effect=OperationalError("gone away"))
        with (database_down, self.assertLogs("apps.common.errors", "ERROR") as logs,
              self.assertLogs("django.request", "ERROR")):
            response = self.client.get("/api/v1/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "Database is unavailable.", "code": "database_unavailable"})
        self.assertIn("GET /api/v1/health/ -> 503 database_unavailable", logs.output[0])
