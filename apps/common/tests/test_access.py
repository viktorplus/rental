"""The access table: every API address against four kinds of visitors, as the "Доступ" table of the README says.

The visitors: not logged in, the tenant (a side of the booking and the author of the review), the landlord (the owner
of the listing) and a stranger: logged in with both roles, but a side of nothing. A request carries no data or only
data that is valid and changes nothing, so the answer shows how far the visitor got: 200 or 204 is allowed, 400 is
allowed but the empty input is wrong, 409 is allowed but the state forbids it, 401 is "log in", 403 is "not you".
"""

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase
from django.urls import get_resolver, reverse
from rest_framework.test import APIClient
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from apps.bookings.choices import BookingStatus
from apps.common.constants import ANON_REQUESTS_PER_MINUTE, ATTEMPTS_PER_MINUTE, USER_REQUESTS_PER_MINUTE
from apps.common.tests.factories import (
    bearer,
    create_booking,
    create_landlord,
    create_listing,
    create_review,
    create_tenant,
    create_user,
)
from apps.reviews.constants import REVIEW_WINDOW_DAYS
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User

# The kinds of visitors in the order they are sent. The visitor who changes data (a tenant who edits his review,
# deletes it, becomes a landlord) goes last, so that the others still find the object as it was.
ORDER = ("anonymous", "landlord", "stranger", "tenant")


@dataclass
class World:
    """The people and the objects the table points at."""

    users: dict[str, User | None]
    listing_id: str
    booking_id: str
    dead_booking_id: str
    review_to_edit_id: str
    review_to_delete_id: str


@dataclass
class Row:
    """One address with one method: the answer for each visitor (anonymous, tenant, landlord, stranger)."""

    name: str
    method: str
    answers: tuple[int, int, int, int]
    kwargs: Callable[[World], dict[str, str]] = lambda world: {}
    data: dict[str, Any] | None = None


def listing(world: World) -> dict[str, str]:
    """The route parameter of the public listing."""
    return {"pk": world.listing_id}


def unknown_photo(world: World) -> dict[str, str]:
    """The route parameters of a photo the public listing does not have: the owner gets as far as 404."""
    return {"pk": world.listing_id, "photo_pk": str(uuid.uuid4())}


def german_text(world: World) -> dict[str, str]:
    """The route parameters of a translation the public listing does not have: the owner gets as far as 404."""
    return {"pk": world.listing_id, "language": "de"}


def booking(world: World) -> dict[str, str]:
    """The route parameter of the waiting booking of the tenant."""
    return {"pk": world.booking_id}


def dead_booking(world: World) -> dict[str, str]:
    """The route parameter of a cancelled booking: its sides may act, but the state refuses every action."""
    return {"pk": world.dead_booking_id}


def review_to_edit(world: World) -> dict[str, str]:
    """The route parameter of the review the tenant edits."""
    return {"pk": world.review_to_edit_id}


def review_to_delete(world: World) -> dict[str, str]:
    """The route parameter of the review the tenant deletes."""
    return {"pk": world.review_to_delete_id}


# Answers go in the order: anonymous, tenant, landlord, stranger. Rows by the "Доступ" table of the README.
TABLE = [
    Row("health", "GET", (200, 200, 200, 200)),
    Row("register", "POST", (400, 400, 400, 400), data={}),
    Row("confirm-email", "POST", (400, 400, 400, 400), data={}),
    Row("password-reset", "POST", (400, 400, 400, 400), data={}),
    Row("password-reset-confirm", "POST", (400, 400, 400, 400), data={}),
    Row("login", "POST", (400, 400, 400, 400), data={}),
    Row("refresh", "POST", (400, 400, 400, 400), data={}),
    Row("logout", "POST", (400, 400, 400, 400), data={}),
    Row("me", "GET", (401, 200, 200, 200)),
    Row("me", "PATCH", (401, 200, 200, 200), data={}),
    Row("land-list", "GET", (200, 200, 200, 200)),
    Row("city-list", "GET", (200, 200, 200, 200)),
    Row("listing-list", "GET", (200, 200, 200, 200)),
    Row("listing-list", "POST", (401, 403, 400, 400), data={}),
    Row("listing-detail", "GET", (200, 200, 200, 200), listing),
    Row("listing-detail", "PATCH", (401, 403, 200, 403), listing, data={}),
    Row("listing-detail", "DELETE", (401, 403, 409, 403), listing),
    Row("listing-my", "GET", (401, 403, 200, 200)),
    Row("listing-reviews", "GET", (200, 200, 200, 200), listing),
    # A photo comes as multipart/form-data: the JSON body of the table is 415 once the owner is let in.
    Row("listing-photo-list", "POST", (401, 403, 415, 403), listing, data={}),
    Row("listing-photo-detail", "DELETE", (401, 403, 404, 403), unknown_photo),
    Row("listing-translation-list", "GET", (401, 403, 200, 403), listing),
    Row("listing-translation-detail", "PUT", (401, 403, 400, 403), german_text, data={}),
    Row("listing-translation-detail", "DELETE", (401, 403, 404, 403), german_text),
    Row("booking-list", "GET", (401, 200, 200, 200)),
    Row("booking-list", "POST", (401, 400, 403, 400), data={}),
    Row("booking-incoming", "GET", (401, 403, 200, 200)),
    Row("booking-detail", "GET", (401, 200, 200, 403), booking),
    Row("booking-confirm", "POST", (401, 403, 409, 403), dead_booking),
    Row("booking-reject", "POST", (401, 403, 409, 403), dead_booking),
    Row("booking-cancel", "POST", (401, 409, 409, 403), dead_booking, data={}),
    Row("review-list", "POST", (401, 400, 403, 400), data={}),
    Row("review-detail", "PATCH", (401, 200, 403, 403), review_to_edit, data={"rating": 4}),
    Row("review-detail", "DELETE", (401, 204, 403, 403), review_to_delete),
    Row("popular-search-list", "GET", (200, 200, 200, 200)),
    Row("popular-listing-list", "GET", (200, 200, 200, 200)),
    Row("schema", "GET", (200, 200, 200, 200)),
    Row("swagger-ui", "GET", (200, 200, 200, 200)),
    Row("redoc", "GET", (200, 200, 200, 200)),
    # Last: the tenant really becomes a landlord, and the stranger already is one (the same answer, 200).
    Row("become-landlord", "POST", (401, 200, 403, 200), data={}),
]


def api_route_names() -> set[str]:
    """Return the names of all routes under api/v1/ that the URL resolver knows."""
    names: set[str] = set()

    def walk(patterns: list[Any], prefix: str) -> None:
        """Go through the patterns and the included lists, keeping the route written so far."""
        for pattern in patterns:
            route = prefix + str(pattern.pattern)
            if hasattr(pattern, "url_patterns"):
                walk(pattern.url_patterns, route)
            elif pattern.name and route.startswith("api/v1/"):
                names.add(pattern.name)

    walk(get_resolver().url_patterns, "")
    return names


def readme_access_rows() -> dict[tuple[str, str], str]:
    """Read the "Доступ" table of the README: (address under api/v1/, method) -> the permission classes.

    A cell may list several addresses; a one-part address ("reject/") continues the address before it.
    """
    text = (Path(settings.BASE_DIR) / "README.md").read_text(encoding="utf-8")
    section = text.split("### Доступ\n", 1)[1].split("\n#", 1)[0]
    rows: dict[tuple[str, str], str] = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not line.startswith("| `") or len(cells) != 3:
            continue
        previous = ""
        for address in re.findall(r"`([^`]+)`", cells[0]):
            if address.count("/") == 1:
                address = previous.rstrip("/").rpartition("/")[0] + "/" + address if previous else address
                address = address.lstrip("/")
            previous = address
            for method in cells[1].split(", "):
                rows[address, method] = cells[2]
    return rows


def table_address(row: Row) -> str:
    """The address of a TABLE row as the README writes it: under api/v1/, with {name} for each route parameter."""
    names = row.kwargs(World({}, *[""] * 5))
    placeholders = {name: str(uuid.UUID(int=number)) for number, name in enumerate(names, 1)}
    address = reverse(row.name, kwargs=placeholders).removeprefix("/api/v1/")
    for name, placeholder in placeholders.items():
        address = address.replace(placeholder, f"{{{name}}}")
    return address


class RequestLimitTests(TestCase):
    """Every address has the request limit of the "user" rate; without login the stricter one of the "anon" rate."""

    client_class = APIClient

    def test_request_over_the_limit_gets_429(self) -> None:
        """One request more than the rate allows in a minute gets 429 throttled; other visitors are not held up."""
        cache.clear()
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        tenant = bearer(create_tenant())
        # The test runner switches this limit off: here it is on, with the rate of the settings.
        with mock.patch.object(UserRateThrottle, "THROTTLE_RATES", rates):
            codes = {self.client.get("/api/v1/health/", **tenant).status_code
                     for _ in range(int(rates["user"].split("/")[0]))}
            response = self.client.get("/api/v1/health/", **tenant)
            others = [self.client.get("/api/v1/health/", **visitor).status_code
                      for visitor in ({}, bearer(create_landlord()))]
        self.assertEqual((codes, response.status_code, response.json()["code"]), ({200}, 429, "throttled"))
        self.assertEqual(others, [200, 200])

    def test_request_without_login_over_the_anon_rate_gets_429(self) -> None:
        """One request without login over the "anon" rate in a minute gets 429; a logged-in user still gets 200."""
        cache.clear()
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        # The test runner switches both limits off: here they are on, with the rates of the settings.
        with (mock.patch.object(AnonRateThrottle, "THROTTLE_RATES", rates),
              mock.patch.object(UserRateThrottle, "THROTTLE_RATES", rates)):
            codes = {self.client.get("/api/v1/health/").status_code for _ in range(int(rates["anon"].split("/")[0]))}
            response = self.client.get("/api/v1/health/")
            logged_in = self.client.get("/api/v1/health/", **bearer(create_tenant())).status_code
        self.assertEqual((codes, response.status_code, response.json()["code"]), ({200}, 429, "throttled"))
        self.assertEqual(logged_in, 200)

    def test_anon_rate_is_the_constant_and_stricter_than_user(self) -> None:
        """The "anon" rate is ANON_REQUESTS_PER_MINUTE a minute and allows fewer requests than the "user" rate."""
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        self.assertEqual(rates["anon"], f"{ANON_REQUESTS_PER_MINUTE}/min")
        # Both rates count a minute: another unit of "user" fails here instead of comparing different periods.
        self.assertLess(ANON_REQUESTS_PER_MINUTE, int(rates["user"].removesuffix("/min")))

    def test_every_rate_is_a_constant(self) -> None:
        """Each throttle rate takes its number from apps.common.constants: no rate is a bare number in settings."""
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        attempts = f"{ATTEMPTS_PER_MINUTE}/min"
        self.assertEqual(rates, {
            "anon": f"{ANON_REQUESTS_PER_MINUTE}/min", "user": f"{USER_REQUESTS_PER_MINUTE}/min",
            "login": attempts, "register": attempts, "confirm_email": attempts, "password_reset": attempts,
        })


class AccessTableTests(TestCase):
    """Each address answers each visitor as the table says."""

    client_class = APIClient

    def setUp(self) -> None:
        """Clear the cache: the login limit keeps its counters there."""
        cache.clear()

    @staticmethod
    def build_world() -> World:
        """Create the visitors and the objects of the table."""
        landlord = create_landlord()
        tenant = create_tenant()
        stranger = create_user("stranger@example.com", TENANT_GROUP, LANDLORD_GROUP)
        public_listing = create_listing(owner=landlord)
        waiting = create_booking(public_listing, tenant, start_in=10)
        dead = create_booking(public_listing, tenant, start_in=30, status=BookingStatus.CANCELLED)
        # Two stays that ended within the review window (REVIEW_WINDOW_DAYS): each with its own review.
        reviews = [create_review(create_booking(public_listing, tenant, start_in=start, status=BookingStatus.COMPLETED))
                   for start in (-REVIEW_WINDOW_DAYS // 3, -REVIEW_WINDOW_DAYS * 2 // 3)]
        return World({"anonymous": None, "tenant": tenant, "landlord": landlord, "stranger": stranger},
                     str(public_listing.pk), str(waiting.pk), str(dead.pk), str(reviews[0].pk), str(reviews[1].pk))

    def send(self, user: User | None, row: Row, world: World) -> int:
        """Send the request of the row as the user (None: without login) and return the status."""
        url = reverse(row.name, kwargs=row.kwargs(world))
        auth = bearer(user) if user else {}
        if row.method == "GET":
            response = self.client.get(url, **auth)
        elif row.method == "DELETE":
            response = self.client.delete(url, **auth)
        else:
            response = getattr(self.client, row.method.lower())(url, row.data, format="json", **auth)
        return response.status_code

    def test_every_address_answers_every_visitor_by_the_table(self) -> None:
        """The status of each address and method for: no login, tenant, landlord, stranger."""
        world = self.build_world()
        kinds = ("anonymous", "tenant", "landlord", "stranger")
        for row in TABLE:
            answers = dict(zip(kinds, row.answers, strict=True))
            for kind in ORDER:
                with self.subTest(address=row.name, method=row.method, visitor=kind):
                    self.assertEqual(self.send(world.users[kind], row, world), answers[kind])

    def test_api_root_is_not_found_for_everyone(self) -> None:
        """/api/v1/ is no address: the common JSON 404 for every visitor, logged in or not."""
        world = self.build_world()
        for kind, user in world.users.items():
            with self.subTest(visitor=kind):
                response = self.client.get("/api/v1/", **(bearer(user) if user else {}))
                self.assertEqual((response.status_code, response.json()["code"]), (404, "not_found"))

    def test_table_has_every_route_of_the_project(self) -> None:
        """A route that the resolver knows and the table does not is a failure: an address nobody checked."""
        in_table = {row.name for row in TABLE}
        self.assertEqual(api_route_names() - in_table, set(), "routes without a row in the access table")
        self.assertEqual(in_table - api_route_names(), set(), "rows of routes that do not exist")

    def test_readme_access_table_is_this_table(self) -> None:
        """The README "Доступ" table has exactly the addresses and methods of TABLE; AllowAny where no login passes."""
        readme = readme_access_rows()
        rows = {(table_address(row), row.method): row for row in TABLE}
        self.assertEqual(set(readme) - set(rows), set(), "README rows that the table does not check")
        self.assertEqual(set(rows) - set(readme), set(), "table rows that the README does not show")
        for key, row in rows.items():
            with self.subTest(address=key[0], method=key[1]):
                self.assertEqual("`AllowAny`" in readme[key], row.answers[0] != 401)
