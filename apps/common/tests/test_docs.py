"""Tests of the API docs: the OpenAPI schema, Swagger and ReDoc."""

import importlib
import json
import re
import uuid
from io import StringIO
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase
from django.urls import resolve, reverse

from apps.common.errors.handlers import api_not_found

COLLECTION = settings.BASE_DIR / "docs" / "postman" / "rental.postman_collection.json"
RULES_COLLECTION = COLLECTION.with_name("rental-rules.postman_collection.json")
README = settings.BASE_DIR / "README.md"
DOCS_ADDRESSES = {"schema/", "docs/", "schema/redoc/"}
OPERATIONS = ("get", "post", "put", "patch", "delete")


def schema_operations(client: Any) -> dict[tuple[str, str], dict[str, Any]]:
    """Return the schema operations as {(METHOD, address under /api/v1/): operation}."""
    paths = client.get("/api/v1/schema/", {"format": "json"}).json()["paths"]
    return {(method.upper(), path.removeprefix("/api/v1/")): operation
            for path, methods in paths.items() for method, operation in methods.items() if method in OPERATIONS}


def collection_requests(collection: Path = COLLECTION) -> list[tuple[str, str, str]]:
    """Return (METHOD, address under base_url with {pk} for variables, name) of every request of the collection."""
    found = []

    def walk(items: list[dict[str, Any]]) -> None:
        """Collect the requests of the items, going into folders."""
        for item in items:
            if "item" in item:
                walk(item["item"])
                continue
            raw = item["request"]["url"]["raw"].removeprefix("{{base_url}}/").split("?")[0]
            found.append((item["request"]["method"], re.sub(r"\{\{\w+\}\}", "{pk}", raw), item["name"]))

    walk(json.loads(collection.read_text(encoding="utf-8"))["item"])
    return found


def readme_api_addresses() -> set[str]:
    """Return the addresses from the first column of the "API" table of the README, without ?query."""
    text = README.read_text(encoding="utf-8")
    table = text.split("\n## API\n", 1)[1].split("\n### ", 1)[0]
    first_cells = [line.split("|")[1] for line in table.splitlines() if line.startswith("| `")]
    return {re.sub(r"\?.*", "", span) for cell in first_cells for span in re.findall(r"`([^`]+)`", cell)
            if re.fullmatch(r"[a-z][\w/{}-]*/(\?\w+=)?", span)}


def readme_limit_rows() -> list[tuple[list[str], str]]:
    """Return the rows of the "Лимиты" section of the README: (the names of the first column, the last column)."""
    section = README.read_text(encoding="utf-8").split("\n### Лимиты\n", 1)[1].split("\n### ", 1)[0]
    rows = []
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if line.startswith("| `"):
            rows.append((re.findall(r"`([^`]+)`", cells[0]), cells[-1]))
    return rows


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

    def test_redoc_page_loads_redoc_2(self) -> None:
        """The ReDoc page takes ReDoc 2 from the CDN: @latest is ReDoc 3, and the page stays blank with it."""
        page = self.client.get("/api/v1/schema/redoc/").content.decode()
        self.assertIn("https://cdn.jsdelivr.net/npm/redoc@2/bundles/redoc.standalone.js", page)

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
            "available_from", "available_to", "city", "guests", "housing_type", "location", "ordering", "page",
            "page_size", "price_max", "price_min", "rooms_max", "rooms_min", "search"])
        self.assertEqual(parameters("/api/v1/listings/my/"), ["page", "page_size"])
        self.assertEqual(parameters("/api/v1/listings/{pk}/"), ["pk"])

    def test_fields_for_one_side_and_null_fields_say_so(self) -> None:
        """A booking may come without review and can_review: its landlord does not get them; each field is explained."""
        schemas = self.client.get("/api/v1/schema/", {"format": "json"}).json()["components"]["schemas"]
        self.assertFalse({"review", "can_review"} & set(schemas["Booking"]["required"]))
        self.assertIn("status", schemas["Booking"]["required"])
        for name, field in (("Booking", "review"), ("Booking", "can_review"), ("Listing", "cover"),
                            ("ListingDetail", "is_machine_translated"), ("ListingDetail", "ai_rating"),
                            ("User", "is_landlord"), ("User", "landlord_verified")):
            with self.subTest(field=f"{name}.{field}"):
                self.assertTrue(schemas[name]["properties"][field].get("description"), "no description")

    def test_schema_is_valid_without_warnings(self) -> None:
        """The spectacular command validates the schema and finds neither errors nor warnings."""
        output = StringIO()
        call_command("spectacular", "--validate", "--fail-on-warn", stdout=output)
        self.assertIn("openapi: 3.", output.getvalue())


class DocsMatchCodeTests(SimpleTestCase):
    """The README and the Postman collection list the same addresses as the code: they cannot drift apart."""

    def test_every_address_is_in_the_readme_api_table(self) -> None:
        """Each address of the schema and the three docs addresses have a row in the "API" table of the README."""
        in_code = {path for _method, path in schema_operations(self.client)} | DOCS_ADDRESSES
        self.assertEqual(in_code - readme_api_addresses(), set(), "addresses without a row in the README")
        self.assertEqual(readme_api_addresses() - in_code, set(), "README rows of addresses that do not exist")

    def test_every_address_and_method_has_a_collection_request(self) -> None:
        """Each (method, address) of the schema is sent by at least one request of the Postman collection."""
        in_collection = {(method, path) for method, path, _name in collection_requests()}
        # The collection names every variable {pk}: the schema parameters ({pk}, {photo_pk}) are compared the same way.
        in_schema = {(method, re.sub(r"\{\w+\}", "{pk}", path)) for method, path in schema_operations(self.client)}
        self.assertEqual(in_schema - in_collection, set(),
                         "addresses without a request in the collection")

    def test_readme_limits_name_what_the_code_has(self) -> None:
        """The "Лимиты" section names only constants of the file of their row and every throttle rate of the settings.

        A row whose last column is a file (`apps/bookings/constants/`, `config/settings.py`) names its constants; a row
        of the table of rates names one scope of DEFAULT_THROTTLE_RATES. A removed constant or a new rate fails here.
        """
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        wrong, scopes = [], set()
        for names, last in readme_limit_rows():
            path = re.fullmatch(r"`([\w/]+?)(?:\.py|/)`", last)
            if path is None:
                scopes.update(names)
                continue
            module = importlib.import_module(path.group(1).replace("/", "."))
            known = set(vars(module)) | set(getattr(module, "REST_FRAMEWORK", {}))
            wrong += [f"{name} in {last}" for name in names if name not in known]
        self.assertEqual(wrong, [], "README names constants that the code does not have")
        self.assertEqual(scopes, set(rates), "the README rates differ from DEFAULT_THROTTLE_RATES")

    def test_every_collection_path_resolves(self) -> None:
        """Each address of the collections is a real route, not the common 404 of an unknown address."""
        for method, path, name in collection_requests() + collection_requests(RULES_COLLECTION):
            with self.subTest(request=name):
                match = resolve("/api/v1/" + path.replace("{pk}", str(uuid.uuid4())))
                self.assertIsNot(match.func, api_not_found, f"{method} {path}")

    def test_collection_is_a_scenario(self) -> None:
        """The folders go in the order of the walk-through, and each scenario request checks its status."""
        items = json.loads(COLLECTION.read_text(encoding="utf-8"))["item"]
        self.assertEqual([item["name"] for item in items], ["1 Вход", "2 Объявление", "3 Бронь", "4 Подтверждение",
                                                            "5 Отзыв", "Защита", "Справочник"])
        # The folder Защита holds a folder per person: their requests are checked as well.
        scenario = [request for folder in items[:-1] for item in folder["item"]
                    for request in item.get("item", [item])]
        for request in scenario:
            with self.subTest(request=request["name"]):
                tests = [event for event in request["event"] if event["listen"] == "test"]
                self.assertIn("pm.test(", "".join(line for event in tests for line in event["script"]["exec"]))

    def test_every_request_of_the_rules_collection_checks_its_answer(self) -> None:
        """Each request of the collection of rules checks the status of its answer; the collection has no password."""
        collection = json.loads(RULES_COLLECTION.read_text(encoding="utf-8"))
        self.assertEqual([item["value"] for item in collection["variable"] if item["key"] == "password"], [""])
        for request in (request for folder in collection["item"] for request in folder["item"]):
            with self.subTest(request=request["name"]):
                tests = [event for event in request["event"] if event["listen"] == "test"]
                self.assertIn("pm.response.to.have.status(",
                              "".join(line for event in tests for line in event["script"]["exec"]))

    def test_collection_scripts_do_not_steer_the_run_from_a_callback(self) -> None:
        """A script that sends a request itself does not choose the next request: the callback runs after the script."""
        for collection in (COLLECTION, RULES_COLLECTION):
            pending = json.loads(collection.read_text(encoding="utf-8"))["item"]
            while pending:
                item = pending.pop()
                pending += item.get("item", [])
                for event in item.get("event", []):
                    script = " ".join(event["script"]["exec"])
                    with self.subTest(request=item["name"]):
                        self.assertFalse("pm.sendRequest" in script and "setNextRequest" in script)

    def test_readme_commands_table_names_every_management_command(self) -> None:
        """Each command of apps/*/management/commands/ has a row in the README table of the commands."""
        text = README.read_text(encoding="utf-8")
        section = text.split("\n### Команды `manage.py`\n", 1)[1].split("\n### ", 1)[0]
        named = {name for line in section.splitlines() if line.startswith("| `")
                 for name in re.findall(r"`(\w+)", line.split("|")[1])}
        commands = {path.stem for path in settings.BASE_DIR.glob("apps/*/management/commands/*.py")
                    if path.stem != "__init__"}
        self.assertEqual(commands - named, set(), "commands without a row in the README")


class SchemaDescriptionTests(SimpleTestCase):
    """The schema describes every action, every query parameter and the errors an address answers with."""

    def test_every_action_has_summary_and_description(self) -> None:
        """No operation of the schema is without a short title and a longer description."""
        for (method, path), operation in schema_operations(self.client).items():
            with self.subTest(action=f"{method} {path}"):
                self.assertTrue(operation.get("summary"), "no summary")
                self.assertTrue(operation.get("description"), "no description")

    def test_every_query_parameter_has_a_description(self) -> None:
        """Filters, search, ordering, pages and the other query parameters tell what they do."""
        for (method, path), operation in schema_operations(self.client).items():
            for parameter in operation.get("parameters", []):
                if parameter["in"] == "query":
                    with self.subTest(parameter=f"{method} {path} ?{parameter['name']}"):
                        self.assertTrue(parameter.get("description"), "no description")

    def test_errors_have_one_body_and_the_codes_of_the_address(self) -> None:
        """Every error response is the ApiError body; login, the catalog and a booking name the codes they give."""
        schema = self.client.get("/api/v1/schema/", {"format": "json"}).json()
        operations = schema_operations(self.client)
        for (method, path), operation in operations.items():
            for code, response in operation["responses"].items():
                if int(code) >= 400:
                    with self.subTest(action=f"{method} {path}", code=code):
                        self.assertEqual(response["content"]["application/json"]["schema"],
                                         {"$ref": "#/components/schemas/ApiError"})
        self.assertEqual(set(schema["components"]["schemas"]["ApiError"]["properties"]), {"detail", "code", "fields"})

        def codes(method: str, path: str) -> set[str]:
            """Return the error codes of the operation."""
            return {code for code in operations[(method, path)]["responses"] if int(code) >= 400}

        self.assertEqual(codes("POST", "auth/login/"), {"400", "401", "429"})
        self.assertEqual(codes("GET", "listings/"), {"400", "401", "404", "429"})
        self.assertEqual(codes("POST", "listings/"), {"400", "401", "403", "409", "429"})
        self.assertEqual(codes("POST", "bookings/{pk}/cancel/"), {"400", "401", "403", "404", "409", "429"})
        self.assertEqual(codes("GET", "health/"), {"401", "429", "503"})
        self.assertEqual(codes("POST", "auth/register/"), {"400", "429"})
