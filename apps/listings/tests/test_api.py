"""Tests of the catalog API: places and listings are read without login, listings come in pages."""

import uuid
from typing import Any

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.common.tests.factories import create_address, create_listing, create_user
from apps.listings.models import City, District, Land, Listing
from apps.users.constants import LANDLORD_GROUP
from apps.users.models import User


def create_landlord(email: str = "verified@example.com") -> User:
    """Create a landlord whom the admin has already verified: only such a landlord's listings are public."""
    return create_user(email, LANDLORD_GROUP, landlord_verified_at=timezone.now())


class LocationApiTests(TestCase):
    """locations/lands/ and locations/cities/: plain lists without pages, open to everyone."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create two lands, a city in each and a district in Berlin."""
        cls.bayern, cls.berlin_land = Land.objects.create(name="Bayern"), Land.objects.create(name="Berlin")
        City.objects.create(name="München", land=cls.bayern)
        berlin = City.objects.create(name="Berlin", land=cls.berlin_land)
        District.objects.create(name="Mitte", city=berlin)

    def test_lands_are_a_plain_list_by_name(self) -> None:
        """Lands come without login as a list without count and next, ordered by name."""
        response = self.client.get("/api/v1/locations/lands/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([land["name"] for land in response.json()], ["Bayern", "Berlin"])

    def test_cities_of_a_land_with_districts(self) -> None:
        """?land= leaves the cities of that land; a city comes with its land name and districts."""
        response = self.client.get("/api/v1/locations/cities/", {"land": self.berlin_land.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{
            "id": str(City.objects.get(name="Berlin").pk), "name": "Berlin", "land": str(self.berlin_land.pk),
            "land_name": "Berlin", "districts": [{"id": str(District.objects.get().pk), "name": "Mitte"}],
        }])

    def test_cities_without_land_are_all_cities(self) -> None:
        """Without ?land= all cities come."""
        response = self.client.get("/api/v1/locations/cities/")
        self.assertEqual([city["name"] for city in response.json()], ["Berlin", "München"])

    def test_unknown_land_gives_empty_list(self) -> None:
        """A well-formed but unknown land is not an error: there are simply no cities."""
        response = self.client.get("/api/v1/locations/cities/", {"land": uuid.uuid4()})
        self.assertEqual((response.status_code, response.json()), (200, []))

    def test_malformed_land_gives_400_with_field(self) -> None:
        """A land that is not a UUID: 400 invalid, the error lies under fields.land."""
        response = self.client.get("/api/v1/locations/cities/", {"land": "berlin"})
        self.assertEqual((response.status_code, response.json()), (400, {
            "detail": "Invalid input.", "code": "invalid", "fields": {"land": ["Must be a valid UUID."]},
        }))

    def test_cities_query_count_does_not_grow(self) -> None:
        """Lands and districts of all cities come in a fixed number of queries, however many cities there are."""
        with self.assertNumQueries(2):
            self.client.get("/api/v1/locations/cities/")
        for number in range(3):
            city = City.objects.create(name=f"Stadt {number}", land=self.bayern)
            District.objects.create(name="Zentrum", city=city)
        with self.assertNumQueries(2):
            self.client.get("/api/v1/locations/cities/")

    def test_places_are_read_only(self) -> None:
        """The place dictionaries have no writing through the API: 405."""
        response = self.client.post("/api/v1/locations/lands/", {"name": "Atlantis"}, format="json")
        self.assertEqual((response.status_code, response.json()["code"]), (405, "method_not_allowed"))


class ListingApiTests(TestCase):
    """listings/ and listings/{pk}/: only public listings, a list in pages, open to everyone."""

    client_class = APIClient
    NOT_FOUND = {"detail": "Listing not found.", "code": "listing_not_found"}

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a public listing and one invisible listing of every kind."""
        cls.landlord = create_landlord()
        cls.public = create_listing(owner=cls.landlord, title="Public")
        cls.hidden = create_listing(owner=cls.landlord, title="Hidden", is_active=False)
        cls.deleted = create_listing(owner=cls.landlord, title="Deleted")
        cls.deleted.delete()
        cls.unverified = create_listing(owner=create_user("new@example.com", LANDLORD_GROUP), title="Unverified")

    def get_list(self, **params: Any) -> dict[str, Any]:
        """Request the catalog and return the response body after checking the 200."""
        response = self.client.get("/api/v1/listings/", params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_list_is_a_page_of_public_listings(self) -> None:
        """The list has count, next, previous and results; only the public listing is in it."""
        body = self.get_list()
        self.assertEqual(set(body), {"count", "next", "previous", "results"})
        self.assertEqual((body["count"], body["next"], body["previous"]), (1, None, None))
        self.assertEqual([listing["title"] for listing in body["results"]], ["Public"])

    def test_detail_of_public_listing(self) -> None:
        """A public listing opens by pk with its address as names."""
        response = self.client.get(f"/api/v1/listings/{self.public.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], str(self.public.pk))
        self.assertEqual(response.json()["address"]["city"], "Berlin")

    def test_invisible_and_unknown_listing_get_404(self) -> None:
        """Hidden, deleted, of an unverified landlord, unknown: one and the same 404 listing_not_found."""
        for name, listing_id in (("hidden", self.hidden.pk), ("deleted", self.deleted.pk),
                                 ("unverified owner", self.unverified.pk), ("unknown", uuid.uuid4())):
            with self.subTest(listing=name), self.assertLogs("apps.common.errors", "WARNING"):
                response = self.client.get(f"/api/v1/listings/{listing_id}/")
                self.assertEqual((response.status_code, response.json()), (404, self.NOT_FOUND))

    def test_pk_that_is_not_uuid_gets_json_404(self) -> None:
        """A pk that is not a UUID matches no address: the common JSON 404."""
        response = self.client.get("/api/v1/listings/abc/")
        self.assertEqual((response.status_code, response.json()["code"]), (404, "not_found"))

    def test_api_has_no_root_page(self) -> None:
        """/api/v1/ itself is not an address: the common JSON 404; the way into the API is Swagger at docs/."""
        response = self.client.get("/api/v1/")
        self.assertEqual((response.status_code, response.json()), (404, {"detail": "Not found.", "code": "not_found"}))

    def test_catalog_is_read_only_here(self) -> None:
        """Writing to the catalog does not exist yet: 405."""
        response = self.client.post("/api/v1/listings/", {}, format="json")
        self.assertEqual((response.status_code, response.json()["code"]), (405, "method_not_allowed"))


class ListingPageTests(TestCase):
    """Pages: 20 by default, page_size up to 50, a page past the end is 404."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create 51 public listings: one more than the largest page."""
        landlord = create_landlord()
        Listing.objects.bulk_create(
            Listing(owner=landlord, address=create_address(), title=f"Flat {number}", description="", price=50,
                    rooms=1, housing_type="studio")
            for number in range(51)
        )

    def test_default_page_size_is_20(self) -> None:
        """Without page_size a page has 20 listings and a link to the next one."""
        body = self.client.get("/api/v1/listings/").json()
        self.assertEqual((body["count"], len(body["results"])), (51, 20))
        self.assertTrue(body["next"].endswith("/api/v1/listings/?page=2"))

    def test_page_size_is_capped_at_50(self) -> None:
        """page_size=1000 gives 50 listings, not 1000."""
        body = self.client.get("/api/v1/listings/", {"page_size": 1000}).json()
        self.assertEqual(len(body["results"]), 50)

    def test_page_past_the_end_gets_404(self) -> None:
        """A page number past the last page: 404 not_found in the common shape."""
        response = self.client.get("/api/v1/listings/", {"page": 99})
        self.assertEqual((response.status_code, response.json()), (404, {"detail": "Invalid page.",
                                                                         "code": "not_found"}))


class ListingQueryCountTests(TestCase):
    """The catalog does not make a query per listing: N and 2N listings cost the same number of queries."""

    client_class = APIClient

    def add_listings(self, count: int) -> None:
        """Create public listings whose addresses have a district: the response reads the city, land and district."""
        landlord = User.objects.filter(email="verified@example.com").first() or create_landlord()
        for number in range(count):
            address = create_address()
            address.district = District.objects.get_or_create(name="Mitte", city=address.city)[0]
            address.save()
            create_listing(owner=landlord, address=address, title=f"Flat {number}")

    def count_list_queries(self) -> int:
        """Request one page with all listings and return how many database queries it made."""
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/api/v1/listings/", {"page_size": 50})
        self.assertEqual(response.status_code, 200)
        return len(queries)

    def test_query_count_does_not_depend_on_listing_count(self) -> None:
        """A page with 3 listings and a page with 6 listings make the same number of queries."""
        self.add_listings(3)
        queries = self.count_list_queries()
        self.add_listings(3)
        with self.assertNumQueries(queries):
            response = self.client.get("/api/v1/listings/", {"page_size": 50})
        self.assertEqual(len(response.json()["results"]), 6)
