"""Tests of the catalog search: filters, text search, ordering and the 400 answers to wrong values."""

import uuid
from datetime import timedelta
from typing import Any

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bookings.constants import MAX_DAYS_AHEAD, MAX_NIGHTS
from apps.common.tests.factories import (
    bearer,
    create_booking,
    create_landlord,
    create_listing,
    create_tenant,
    create_user,
)
from apps.listings.constants import MAX_GUESTS, MIN_GUESTS
from apps.listings.models import Address, City, District, Land, Listing
from apps.users.constants import LANDLORD_GROUP
from apps.users.models import User


def create_place(land: str, city: str, district: str | None = None) -> tuple[City, District | None]:
    """Create a land, a city in it and, if named, a district of the city."""
    city_obj = City.objects.create(name=city, land=Land.objects.get_or_create(name=land)[0])
    return city_obj, District.objects.create(name=district, city=city_obj) if district else None


def address_in(city: City, district: District | None = None) -> Address:
    """Create a new address in this city: the house number comes from the count of addresses."""
    return Address.objects.create(city=city, district=district, street="Hauptstraße",
                                  house_number=str(Address.objects.count() + 1), postal_code="10115")


class ListingSearchTests(TestCase):
    """Three public listings in Berlin and München; a hidden one and one of an unverified landlord never come."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create the places and the listings; they are created in the order A, B, C."""
        berlin, mitte = create_place("Berlin", "Berlin", "Mitte")
        munich, schwabing = create_place("Bayern", "München", "Schwabing")
        cls.landlord = create_landlord()
        create_listing(owner=cls.landlord, address=address_in(berlin, mitte), title="Altbau mit Garten",
                       description="Hell", price=50, rooms=1, max_guests=2,
                       housing_type="studio")
        create_listing(owner=cls.landlord, address=address_in(munich, schwabing), title="Loft",
                       description="Nahe der Uni", price=120, rooms=3, max_guests=4,
                       housing_type="apartment")
        create_listing(owner=cls.landlord, address=address_in(munich), title="Haus am See", description="Ruhig",
                       price=200, rooms=5, max_guests=MAX_GUESTS, housing_type="house")
        create_listing(owner=cls.landlord, address=address_in(berlin, mitte), title="Hidden Garten Haus",
                       description="Uni", price=100, rooms=3, housing_type="house", is_active=False)
        create_listing(owner=create_user("new@example.com", LANDLORD_GROUP), address=address_in(munich),
                       title="Unverified Garten Haus", description="Uni", price=100, rooms=3, housing_type="house")

    def titles(self, **params: Any) -> list[str]:
        """Request the catalog with these parameters and return the titles in the order of the answer."""
        response = self.client.get("/api/v1/listings/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return [listing["title"] for listing in response.json()["results"]]

    def test_filters_search_and_ordering(self) -> None:
        """Every parameter alone and in combinations; the default order is the newest first."""
        a, b, c = "Altbau mit Garten", "Loft", "Haus am See"
        table = [
            ({}, [c, b, a]),
            ({"price_min": 100}, [c, b]),
            ({"price_max": 120}, [b, a]),
            ({"price_min": 100, "price_max": 150}, [b]),
            ({"price_min": "120.00", "price_max": "120.00"}, [b]),
            ({"rooms_min": 3}, [c, b]),
            ({"rooms_max": 1}, [a]),
            ({"rooms_min": 2, "rooms_max": 4}, [b]),
            ({"guests": MIN_GUESTS}, [c, b, a]),
            ({"guests": 4}, [c, b]),
            ({"guests": 5}, [c]),
            ({"guests": MAX_GUESTS}, [c]),
            ({"housing_type": "house"}, [c]),
            ({"location": "mitte"}, [a]),
            ({"location": "München"}, [c, b]),
            ({"location": "bayern"}, [c, b]),
            ({"location": "BERL"}, [a]),
            ({"location": "Hamburg"}, []),
            ({"search": "garten"}, [a]),
            ({"search": "uni"}, [b]),
            ({"location": "München", "price_max": 150}, [b]),
            ({"search": "haus", "housing_type": "house"}, [c]),
            ({"ordering": "price"}, [a, b, c]),
            ({"ordering": "-price"}, [c, b, a]),
            ({"ordering": "created_at"}, [a, b, c]),
            ({"ordering": "-created_at"}, [c, b, a]),
            ({"location": "München", "ordering": "price"}, [b, c]),
            ({"price_min": "", "location": ""}, [c, b, a]),
        ]
        for params, expected in table:
            with self.subTest(**params):
                self.assertEqual(self.titles(**params), expected)

    def test_city_is_exact(self) -> None:
        """?city= leaves the listings of that city only: Essen is not a part of Hessen; not an id of a city is 400."""
        essen, wiesbaden = create_place("Nordrhein-Westfalen", "Essen")[0], create_place("Hessen", "Wiesbaden")[0]
        for city in (essen, wiesbaden):
            create_listing(owner=self.landlord, address=address_in(city), title=city.name)
        self.assertEqual(self.titles(city=essen.pk), ["Essen"])
        self.assertEqual(self.titles(city=essen.pk, location="hessen"), [])
        for wrong in ("Essen", uuid.uuid4()):
            response = self.client.get("/api/v1/listings/", {"city": wrong})
            self.assertEqual((response.status_code, list(response.json()["fields"])), (400, ["city"]))

    def test_wrong_values_are_400_with_fields(self) -> None:
        """Not a number or a choice, half a room or guest, guests out of bounds, an unknown ordering, min above max.

        Each is 400 invalid with the one parameter under fields.
        """
        table = [
            ({"price_min": "cheap"}, "price_min"),
            ({"rooms_max": "two"}, "rooms_max"),
            ({"guests": MIN_GUESTS - 1}, "guests"),
            ({"guests": MAX_GUESTS + 1}, "guests"),
            ({"guests": "many"}, "guests"),
            ({"guests": "2.5"}, "guests"),
            ({"rooms_min": "2.5"}, "rooms_min"),
            ({"rooms_max": "2.5"}, "rooms_max"),
            ({"housing_type": "castle"}, "housing_type"),
            ({"ordering": "title"}, "ordering"),
            ({"ordering": "price,-owner"}, "ordering"),
            ({"price_min": 200, "price_max": 100}, "price_min"),
            ({"rooms_min": 4, "rooms_max": 2}, "rooms_min"),
        ]
        for params, field in table:
            with self.subTest(**params):
                response = self.client.get("/api/v1/listings/", params)
                self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid"))
                self.assertEqual(list(response.json()["fields"]), [field])

    def test_my_listings_ignore_catalog_filters(self) -> None:
        """listings/my/ is not the catalog: the filters are not applied there, all own listings come."""
        response = self.client.get("/api/v1/listings/my/", {"price_min": 1000, "ordering": "title"},
                                   **bearer(self.landlord))
        self.assertEqual((response.status_code, response.json()["count"]), (200, 4))


class ListingSearchPageTests(TestCase):
    """The filters do not change the page rules or the number of queries."""

    client_class = APIClient

    def add_listings(self, count: int) -> None:
        """Create public listings in München Schwabing: the answer reads the city, land and district."""
        city = City.objects.filter(name="München").first() or create_place("Bayern", "München", "Schwabing")[0]
        owner = User.objects.filter(email="verified@example.com").first() or create_landlord()
        for number in range(count):
            create_listing(owner=owner, address=address_in(city, city.districts.first()), title=f"Flat {number}",
                           price=60)

    def test_page_size_is_capped_with_filters(self) -> None:
        """page_size=1000 with a filter gives 50 listings of 51 matching ones."""
        self.add_listings(51)
        body = self.client.get("/api/v1/listings/", {"location": "schwabing", "page_size": 1000}).json()
        self.assertEqual((body["count"], len(body["results"])), (51, 50))

    def test_equal_values_do_not_repeat_across_pages(self) -> None:
        """Listings with one price and one creation time come one per page in id order, by any ordering."""
        self.add_listings(4)
        Listing.objects.update(created_at=timezone.now())
        expected = [str(pk) for pk in sorted(Listing.objects.values_list("pk", flat=True))]
        for params in ({"ordering": "price"}, {"ordering": "-price"}, {"ordering": "-reviews_count"},
                       {"ordering": "-views_count"}, {}):
            with self.subTest(**params):
                pages = [self.client.get("/api/v1/listings/", {**params, "page_size": 1, "page": page})
                         .json()["results"][0]["id"] for page in range(1, 5)]
                self.assertEqual(pages, expected)

    def test_query_count_with_filters_does_not_grow(self) -> None:
        """3 and 6 found listings cost the same number of queries, with filters, search and ordering on."""
        params = {"location": "schwabing", "price_max": 100, "search": "flat", "ordering": "-price"}

        def count_queries() -> int:
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get("/api/v1/listings/", params)
            self.assertEqual(response.status_code, 200)
            return len(queries)

        self.add_listings(3)
        queries = count_queries()
        self.add_listings(3)
        with self.assertNumQueries(queries):
            response = self.client.get("/api/v1/listings/", params)
        self.assertEqual(response.json()["count"], 6)


def day(offset: int) -> str:
    """Return the date offset days from today as an ISO string."""
    return (timezone.localdate() + timedelta(days=offset)).isoformat()


class ListingFreeDatesTests(TestCase):
    """available_from and available_to: only listings with no booking that holds a night in between."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Four listings with a booking on days 10-13 in different statuses, a stale request over them, a free one."""
        landlord, tenant = create_landlord(), create_tenant()
        for status in ("confirmed", "pending", "cancelled", "rejected"):
            listing = create_listing(owner=landlord, title=status)
            create_booking(listing, tenant, start_in=10, nights=3, status=status)
        create_listing(owner=landlord, title="free")
        stale = create_listing(owner=landlord, title="stale")
        create_booking(stale, tenant, start_in=-1, nights=20)

    def titles(self, **params: Any) -> set[str]:
        """Request the catalog with these parameters and return the set of titles."""
        response = self.client.get("/api/v1/listings/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return {listing["title"] for listing in response.json()["results"]}

    def test_free_dates(self) -> None:
        """Confirmed and pending bookings hold their nights; a stay may start on another one's check-out day."""
        everything = {"confirmed", "pending", "cancelled", "rejected", "free", "stale"}
        table = [
            ((10, 13), everything - {"confirmed", "pending"}),
            ((12, 20), everything - {"confirmed", "pending"}),
            ((13, 15), everything),
            ((7, 10), everything),
            ((7, 11), everything - {"confirmed", "pending"}),
        ]
        for (start, end), expected in table:
            with self.subTest(start=start, end=end):
                self.assertEqual(self.titles(available_from=day(start), available_to=day(end)), expected)

    def test_free_dates_come_in_pairs(self) -> None:
        """One date without the other, or check-out not after check-in: 400 invalid, the key under fields."""
        table = [
            ({"available_from": day(10)}, "available_to"),
            ({"available_to": day(10)}, "available_from"),
            ({"available_from": day(10), "available_to": day(10)}, "available_to"),
            ({"available_from": "tomorrow", "available_to": day(10)}, "available_from"),
        ]
        for params, field in table:
            with self.subTest(**params):
                response = self.client.get("/api/v1/listings/", params)
                self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid"))
                self.assertEqual(list(response.json()["fields"]), [field])

    def test_free_dates_follow_the_booking_rules(self) -> None:
        """Dates a booking would not take are 400 with the words of the booking error: past, too far, too long."""
        table = [
            ({"available_from": day(-1), "available_to": day(2)},
             {"available_from": ["Start date cannot be in the past"]}),
            ({"available_from": day(MAX_DAYS_AHEAD + 1), "available_to": day(MAX_DAYS_AHEAD + 3)},
             {"available_from": [f"Start date cannot be more than {MAX_DAYS_AHEAD} days ahead"]}),
            ({"available_from": day(1), "available_to": day(MAX_NIGHTS + 2)},
             {"available_to": [f"Booking cannot be longer than {MAX_NIGHTS} nights"]}),
        ]
        for params, fields in table:
            with self.subTest(**params):
                response = self.client.get("/api/v1/listings/", params)
                self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid"))
                self.assertEqual(response.json()["fields"], fields)

    def test_free_dates_at_the_limits_pass(self) -> None:
        """Check-in today, check-in on the last day ahead, a stay of the longest number of nights: 200."""
        for start, end in ((0, 2), (MAX_DAYS_AHEAD, MAX_DAYS_AHEAD + 1), (40, 40 + MAX_NIGHTS)):
            with self.subTest(start=start, end=end):
                self.titles(available_from=day(start), available_to=day(end))
