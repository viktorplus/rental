"""Tests of the API docs: the OpenAPI schema, Swagger and ReDoc."""

from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase
from django.urls import reverse


class ApiDocsTests(SimpleTestCase):
    """The schema builds without remarks, the docs pages open without login."""

    def test_docs_addresses_follow_api_table(self) -> None:
        """The docs route names lead to the addresses from the API table."""
        addresses = {name: reverse(name) for name in ("schema", "swagger-ui", "redoc")}
        self.assertEqual(addresses, {"schema": "/api/v1/schema/", "swagger-ui": "/api/v1/docs/",
                                     "redoc": "/api/v1/schema/redoc/"})

    def test_schema_and_pages_open(self) -> None:
        """The schema, Swagger and ReDoc answer 200."""
        for url in ("/api/v1/schema/", "/api/v1/docs/", "/api/v1/schema/redoc/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_schema_describes_health(self) -> None:
        """The schema has the health/ address with its description and response, the API title and version."""
        schema = self.client.get("/api/v1/schema/", {"format": "json"}).json()
        self.assertEqual((schema["info"]["title"], schema["info"]["version"]), ("Rental API", "1.0.0"))
        self.assertIn("/api/v1/health/", schema["paths"])
        self.assertEqual(schema["paths"]["/api/v1/health/"]["get"]["description"],
                         "Reports that the server is running and the database responds.")
        self.assertEqual(set(schema["components"]["schemas"]["Health"]["properties"]), {"status", "database"})

    def test_schema_describes_catalog(self) -> None:
        """The catalog addresses are in the schema: ?land= of the cities, filters and pages, {pk} as in the code."""
        paths = self.client.get("/api/v1/schema/", {"format": "json"}).json()["paths"]
        self.assertLessEqual({"/api/v1/locations/lands/", "/api/v1/locations/cities/", "/api/v1/listings/",
                              "/api/v1/listings/{pk}/"}, set(paths))

        def parameters(path: str) -> list[str]:
            """Return the names of the GET parameters of the address."""
            return [parameter["name"] for parameter in paths[path]["get"].get("parameters", [])]

        self.assertEqual(parameters("/api/v1/locations/cities/"), ["land"])
        self.assertEqual(parameters("/api/v1/listings/"), [
            "available_from", "available_to", "housing_type", "location", "ordering", "page", "page_size",
            "price_max", "price_min", "rooms_max", "rooms_min", "search"])
        self.assertEqual(parameters("/api/v1/listings/my/"), ["page", "page_size"])
        self.assertEqual(parameters("/api/v1/listings/{pk}/"), ["pk"])

    def test_schema_is_valid_without_warnings(self) -> None:
        """The spectacular command validates the schema and finds neither errors nor warnings."""
        output = StringIO()
        call_command("spectacular", "--validate", "--fail-on-warn", stdout=output)
        self.assertIn("openapi: 3.", output.getvalue())
