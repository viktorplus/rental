"""Tests of the owner's listing API: create, edit, hide, delete, my listings and who sees what."""

import uuid
from typing import Any
from unittest import mock

from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.common.tests.factories import (
    bearer,
    create_address,
    create_booking,
    create_landlord,
    create_listing,
    create_user,
)
from apps.listings.models import Address, City, District, Land, Listing
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import OutboxMail, User

NOT_FOUND = {"detail": "Listing not found.", "code": "listing_not_found"}


class ListingWriteTestCase(TestCase):
    """The common start: a verified landlord, another landlord, a tenant and a city to put addresses in."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create the people and the city Berlin."""
        cls.landlord = create_landlord()
        cls.other = create_landlord("other@example.com")
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)
        cls.city = City.objects.create(name="Berlin", land=Land.objects.create(name="Berlin"))

    def listing_data(self, **address: Any) -> dict[str, Any]:
        """Return the body of a new listing; the address keys passed in replace the default ones."""
        return {
            "title": "Altbau in Mitte", "description": "Hell und ruhig", "price": "80.00", "rooms": 2,
            "max_guests": 3, "housing_type": "apartment",
            "address": {"city": str(self.city.pk), "street": "Torstraße", "house_number": "5", "apartment": "",
                        "postal_code": "10119", **address},
        }

    def post(self, user: User, data: dict[str, Any]) -> Any:
        """Send POST listings/ as this user."""
        return self.client.post("/api/v1/listings/", data, format="json", **bearer(user))


class ListingCreateTests(ListingWriteTestCase):
    """POST listings/: a landlord creates a listing; the address is found or created; a taken one is 409."""

    def test_landlord_creates_listing_with_new_address(self) -> None:
        """201, the response is the listing with its address; the owner is the one who sent the request."""
        response = self.post(self.landlord, self.listing_data())
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual((body["is_mine"], body["title"], body["price"]), (True, "Altbau in Mitte", "80.00"))
        self.assertEqual(Listing.objects.get(pk=body["id"]).owner, self.landlord)
        self.assertEqual((body["address"]["street"], body["address"]["city"]), ("Torstraße", "Berlin"))
        self.assertEqual(Address.objects.count(), 1)

    def test_existing_address_is_found_ignoring_case(self) -> None:
        """The same address in other letter case is the address that is already there, not a new one."""
        address = Address.objects.create(city=self.city, street="Torstraße", house_number="5a", postal_code="10119")
        response = self.post(self.landlord, self.listing_data(street="TORSTRAßE", house_number="5A"))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Address.objects.count(), 1)
        self.assertEqual(Listing.objects.get(pk=response.json()["id"]).address, address)

    def test_existing_address_with_other_district_is_400(self) -> None:
        """A known address sent with another district, or with one while it has none: 400, nothing is created."""
        mitte = District.objects.create(city=self.city, name="Mitte")
        pankow = District.objects.create(city=self.city, name="Pankow")
        Address.objects.create(city=self.city, street="Torstraße", house_number="5", postal_code="10119",
                               district=mitte)
        Address.objects.create(city=self.city, street="Torstraße", house_number="6", postal_code="10119")
        for house_number in ("5", "6"):
            with self.subTest(house_number=house_number):
                response = self.post(self.landlord, self.listing_data(house_number=house_number,
                                                                      district=str(pankow.pk)))
                self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid"))
                self.assertEqual(response.json()["fields"],
                                 {"address": ["This address is already registered with another district."]})
        self.assertEqual((Listing.objects.count(), Address.objects.count()), (0, 2))

    def test_existing_address_with_same_or_no_district_is_reused(self) -> None:
        """A known address sent with its own district, or without a district, is the address that is already there."""
        mitte = District.objects.create(city=self.city, name="Mitte")
        address = Address.objects.create(city=self.city, street="Torstraße", house_number="5", postal_code="10119",
                                         district=mitte)
        for owner, district in ((self.landlord, {"district": str(mitte.pk)}), (self.other, {})):
            with self.subTest(district=district):
                response = self.post(owner, self.listing_data(**district))
                self.assertEqual(response.status_code, 201)
                self.assertEqual(Listing.objects.get(pk=response.json()["id"]).address, address)
                Listing.objects.get(pk=response.json()["id"]).delete()
        self.assertEqual(Address.objects.count(), 1)

    def test_taken_address_is_409(self) -> None:
        """A live listing at the address already: 409 address_taken, nothing is created."""
        self.post(self.other, self.listing_data())
        with self.assertLogs("apps.common.errors", "WARNING"):
            response = self.post(self.landlord, self.listing_data(street="torstraße"))
        self.assertEqual((response.status_code, response.json()["code"]), (409, "address_taken"))
        self.assertEqual(Listing.objects.count(), 1)

    def test_deleted_listing_frees_the_address(self) -> None:
        """A deleted listing does not hold the address: a new listing there is 201."""
        listing = Listing.objects.get(pk=self.post(self.other, self.listing_data()).json()["id"])
        listing.delete()
        self.assertEqual(self.post(self.landlord, self.listing_data()).status_code, 201)

    def test_create_needs_a_landlord(self) -> None:
        """Without login 401; a tenant without the landlord role 403 permission_denied."""
        response = self.client.post("/api/v1/listings/", self.listing_data(), format="json")
        self.assertEqual((response.status_code, response.json()["code"]), (401, "not_authenticated"))
        response = self.post(self.tenant, self.listing_data())
        self.assertEqual((response.status_code, response.json()["code"]), (403, "permission_denied"))

    def test_invalid_data_is_400_with_fields(self) -> None:
        """A zero price and a bad postal code: 400 invalid, the errors lie under their fields."""
        data = {**self.listing_data(postal_code="1011"), "price": "0"}
        response = self.post(self.landlord, data)
        self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid"))
        self.assertEqual(set(response.json()["fields"]), {"price", "address"})
        self.assertIn("postal_code", response.json()["fields"]["address"])

    def test_constraint_without_field_validator_is_400(self) -> None:
        """The price validator is gone, its CHECK stays: the model check of the service answers 400, not 500.

        Django keeps Field.validators as a cached_property: its value lives in the field's __dict__, so
        mock.patch.dict over that __dict__ takes the validators away for this test and puts them back after.
        """
        price = Listing._meta.get_field("price")
        with mock.patch.dict(price.__dict__, {"validators": []}):
            response = self.post(self.landlord, {**self.listing_data(), "price": "0"})
        self.assertEqual((response.status_code, response.json()["code"]), (400, "invalid"))
        self.assertEqual(response.json()["fields"], {
            "non_field_errors": ["Constraint “listing_price_positive” is violated."],
        })
        self.assertFalse(Listing.objects.exists())

    def test_form_without_is_active_creates_an_active_listing(self) -> None:
        """A multipart form has no is_active: the default of the model, as in JSON; "false" hides the listing."""
        data = self.listing_data()
        address = {f"address.{name}": value for name, value in data.pop("address").items()}
        for house, extra, active in (("1", {}, True), ("2", {"is_active": "false"}, False)):
            with self.subTest(**extra):
                form = {**data, **address, "address.house_number": house, **extra}
                response = self.client.post("/api/v1/listings/", form, format="multipart", **bearer(self.landlord))
                self.assertEqual((response.status_code, response.json().get("is_active")), (201, active))

    def test_postal_code_takes_latin_digits_only(self) -> None:
        """Digits of another script are digits for a regular expression, but not a postal code: 400."""
        response = self.post(self.landlord, self.listing_data(postal_code="١٢٣٤٥"))
        self.assertEqual((response.status_code, list(response.json()["fields"])), (400, ["address"]))

    def test_permission_without_the_group_is_the_whole_role(self) -> None:
        """A person with the landlord permission of their own, outside the group, has their listing in the catalog."""
        person = create_user("own.right@example.com", landlord_verified_at=timezone.now())
        person.user_permissions.add(Permission.objects.get(codename="add_listing"))
        response = self.post(person, self.listing_data())
        self.assertEqual(response.status_code, 201)
        catalog = self.client.get("/api/v1/listings/").json()["results"]
        self.assertEqual([listing["id"] for listing in catalog], [response.json()["id"]])

    def test_unverified_landlord_sees_new_listing_only_in_my(self) -> None:
        """A landlord the admin has not verified yet: the listing is created and in my, but not in the catalog."""
        newcomer = create_user("new@example.com", LANDLORD_GROUP)
        listing_id = self.post(newcomer, self.listing_data()).json()["id"]
        self.assertEqual(self.client.get("/api/v1/listings/").json()["count"], 0)
        my = self.client.get("/api/v1/listings/my/", **bearer(newcomer)).json()
        self.assertEqual([listing["id"] for listing in my["results"]], [listing_id])
        self.assertEqual(self.client.get(f"/api/v1/listings/{listing_id}/", **bearer(newcomer)).status_code, 200)


class ListingEditTests(ListingWriteTestCase):
    """PATCH listings/{pk}/: only the owner; the active switch hides a listing; PUT does not exist."""

    def setUp(self) -> None:
        """Every test starts with a public listing of the landlord at a price of 80."""
        self.listing = create_listing(owner=self.landlord)

    def patch(self, user: User, data: dict[str, Any]) -> Any:
        """Send PATCH listings/{pk}/ as this user."""
        return self.client.patch(f"/api/v1/listings/{self.listing.pk}/", data, format="json", **bearer(user))

    def test_owner_changes_price_and_hides_listing(self) -> None:
        """200 with the new data; a hidden listing leaves the catalog but stays open to its owner."""
        response = self.patch(self.landlord, {"price": "95.50", "is_active": False})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["price"], response.json()["is_active"], response.json()["is_mine"]),
                         ("95.50", False, True))
        self.assertEqual(self.client.get("/api/v1/listings/").json()["count"], 0)
        self.assertEqual(self.client.get(f"/api/v1/listings/{self.listing.pk}/", **bearer(self.landlord)).status_code,
                         200)
        self.assertEqual(self.patch(self.landlord, {"is_active": True}).json()["is_active"], True)

    def test_hiding_rejects_waiting_requests_and_mails_their_tenants(self) -> None:
        """Hiding rejects the requests that wait for an answer; confirmed stays and past requests stay as they were.

        One tenant is a landlord in both roles: the mail still goes to the tenant of the request. Showing the listing
        again does not bring the requests back.
        """
        both_roles = create_user("both@example.com", LANDLORD_GROUP, TENANT_GROUP)
        waiting = [create_booking(self.listing, self.tenant, start_in=10),
                   create_booking(self.listing, both_roles, start_in=30)]
        confirmed = create_booking(self.listing, self.tenant, start_in=20, status=BookingStatus.CONFIRMED)
        # The check-in day has passed without an answer: complete_bookings expires it, hiding leaves it.
        stale = create_booking(self.listing, self.tenant, start_in=-1)
        self.assertEqual(self.patch(self.landlord, {"is_active": False}).status_code, 200)
        self.assertEqual(self.patch(self.landlord, {"is_active": True}).status_code, 200)
        statuses = {booking.pk: Booking.objects.get(pk=booking.pk).status for booking in (*waiting, confirmed, stale)}
        self.assertEqual(statuses, {waiting[0].pk: BookingStatus.REJECTED, waiting[1].pk: BookingStatus.REJECTED,
                                    confirmed.pk: BookingStatus.CONFIRMED, stale.pk: BookingStatus.PENDING})
        mails = OutboxMail.objects.values_list("to", "subject")
        self.assertEqual(sorted(mails), [(email, f"Booking rejected: {self.listing.title}")
                                         for email in sorted((self.tenant.email, both_roles.email))])

    def test_editing_a_shown_listing_keeps_its_requests(self) -> None:
        """A new price of a listing in the catalog rejects nothing."""
        booking = create_booking(self.listing, self.tenant)
        self.assertEqual(self.patch(self.landlord, {"price": "90.00"}).status_code, 200)
        self.assertEqual(Booking.objects.get(pk=booking.pk).status, BookingStatus.PENDING)

    def test_patch_does_not_change_address(self) -> None:
        """The address is not among the edit fields: it stays as it was, so PATCH has no 409."""
        address = self.listing.address
        response = self.patch(self.landlord, {"address": {"street": "Neue Straße"}, "title": "Neu"})
        self.assertEqual(response.status_code, 200)
        self.listing.refresh_from_db()
        self.assertEqual((self.listing.title, self.listing.address), ("Neu", address))

    def test_invalid_value_is_400(self) -> None:
        """A price of zero: 400 with fields.price, the listing keeps its price."""
        response = self.patch(self.landlord, {"price": "0"})
        self.assertEqual((response.status_code, list(response.json()["fields"])), (400, ["price"]))
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.price, 80)

    def test_put_is_405(self) -> None:
        """A full replacement does not exist: PUT is 405 method_not_allowed, Allow does not name it."""
        response = self.client.put(f"/api/v1/listings/{self.listing.pk}/", self.listing_data(), format="json",
                                   **bearer(self.landlord))
        self.assertEqual((response.status_code, response.json()["code"]), (405, "method_not_allowed"))
        self.assertNotIn("PUT", response["Allow"])

    def test_new_price_does_not_change_booking(self) -> None:
        """A booking keeps the night price it was made with: a new listing price is only for new bookings."""
        booking = create_booking(self.listing, self.tenant)
        self.patch(self.landlord, {"price": "120.00"})
        booking.refresh_from_db()
        self.assertEqual((booking.price_per_night, booking.total_price), (80, 240))


class ListingDeleteTests(ListingWriteTestCase):
    """DELETE listings/{pk}/: soft deletion by the owner."""

    def test_owner_deletes_listing_softly(self) -> None:
        """204; the row stays with deleted_at, the listing leaves the catalog and my; a second DELETE is 404."""
        listing = create_listing(owner=self.landlord)
        url = f"/api/v1/listings/{listing.pk}/"
        response = self.client.delete(url, **bearer(self.landlord))
        self.assertEqual((response.status_code, response.content), (204, b""))
        self.assertIsNotNone(Listing.all_objects.get(pk=listing.pk).deleted_at)
        self.assertEqual(self.client.get("/api/v1/listings/").json()["count"], 0)
        self.assertEqual(self.client.get("/api/v1/listings/my/", **bearer(self.landlord)).json()["count"], 0)
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assertEqual(self.client.delete(url, **bearer(self.landlord)).json(), NOT_FOUND)

    def test_listing_with_bookings_ahead_is_409(self) -> None:
        """A request still waiting or a confirmed stay that has not ended: 409 listing_has_bookings, it stays."""
        tenant = create_user("guest@example.com", TENANT_GROUP)
        table = [
            # bookings of the listing: (check-in in days, nights, status); status code of DELETE
            ([(10, 3, "pending")], 409),
            ([(10, 3, "confirmed")], 409),
            ([(-1, 3, "confirmed")], 409),
            ([(0, 2, "pending")], 409),
            ([(-1, 2, "pending")], 204),
            ([(-10, 3, "completed"), (10, 3, "cancelled"), (12, 3, "rejected"), (14, 3, "expired")], 204),
        ]
        for bookings, status in table:
            with self.subTest(bookings=bookings):
                listing = create_listing(owner=self.landlord)
                for start_in, nights, booking_status in bookings:
                    create_booking(listing, tenant, start_in=start_in, nights=nights, status=booking_status)
                if status == 204:
                    response = self.client.delete(f"/api/v1/listings/{listing.pk}/", **bearer(self.landlord))
                    self.assertEqual(response.status_code, 204)
                else:
                    with self.assertLogs("apps.common.errors", "WARNING"):
                        response = self.client.delete(f"/api/v1/listings/{listing.pk}/", **bearer(self.landlord))
                    self.assertEqual((response.status_code, response.json()["code"]), (409, "listing_has_bookings"))
                    self.assertTrue(Listing.objects.filter(pk=listing.pk).exists())


class ListingVisibilityTests(ListingWriteTestCase):
    """The visibility table: public, own (also hidden), another's hidden 404, another's visible to change 403."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create one listing of every kind; the unverified one belongs to a landlord the admin has not verified."""
        super().setUpTestData()
        cls.newcomer = create_user("new@example.com", LANDLORD_GROUP)
        cls.listings = {
            "public": create_listing(owner=cls.landlord),
            "hidden": create_listing(owner=cls.landlord, is_active=False),
            "deleted": create_listing(owner=cls.landlord),
            "unverified": create_listing(owner=cls.newcomer),
        }
        cls.listings["deleted"].delete()

    def request(self, method: str, user: User | None, kind: str) -> Any:
        """Send the request as this user, or without login if user is None."""
        headers = bearer(user) if user else {}
        url = f"/api/v1/listings/{self.listings[kind].pk}/"
        return getattr(self.client, method)(url, {}, format="json", **headers)

    def test_visibility_table(self) -> None:
        """Every row: who, what listing, which method -> the status and the code."""
        owner, newcomer, other, tenant = self.landlord, self.newcomer, self.other, self.tenant
        table = [
            # who, method, listing, status, code
            (None, "get", "public", 200, None),
            (other, "get", "public", 200, None),
            (owner, "get", "hidden", 200, None),
            (None, "get", "hidden", 404, "listing_not_found"),
            (other, "get", "hidden", 404, "listing_not_found"),
            (owner, "get", "deleted", 404, "listing_not_found"),
            (newcomer, "get", "unverified", 200, None),
            (None, "get", "unverified", 404, "listing_not_found"),
            (other, "get", "unverified", 404, "listing_not_found"),
            (owner, "patch", "public", 200, None),
            (owner, "patch", "hidden", 200, None),
            (newcomer, "patch", "unverified", 200, None),
            (None, "patch", "public", 401, "not_authenticated"),
            (tenant, "patch", "public", 403, "permission_denied"),
            (other, "patch", "public", 403, "permission_denied"),
            (other, "patch", "hidden", 404, "listing_not_found"),
            (owner, "patch", "deleted", 404, "listing_not_found"),
            (None, "delete", "public", 401, "not_authenticated"),
            (other, "delete", "public", 403, "permission_denied"),
            (other, "delete", "hidden", 404, "listing_not_found"),
            (owner, "delete", "deleted", 404, "listing_not_found"),
        ]
        # The 404 answers are domain errors: the common handler writes a warning for each of them.
        with self.assertLogs("apps.common.errors", "WARNING"):
            for user, method, kind, status, code in table:
                with self.subTest(user=user and user.email, method=method, listing=kind):
                    response = self.request(method, user, kind)
                    self.assertEqual(response.status_code, status)
                    if code:
                        self.assertEqual(response.json()["code"], code)


class MyListingsTests(ListingWriteTestCase):
    """GET listings/my/: all live listings of the landlord in pages, hidden ones too, the newest first."""

    def test_my_listings_are_own_live_ones(self) -> None:
        """Own public and hidden come, newest first; deleted and another landlord's do not."""
        older = create_listing(owner=self.landlord, title="Older")
        hidden = create_listing(owner=self.landlord, title="Hidden", is_active=False)
        create_listing(owner=self.landlord, title="Deleted").delete()
        create_listing(owner=self.other, title="Other")
        body = self.client.get("/api/v1/listings/my/", **bearer(self.landlord)).json()
        self.assertEqual(set(body), {"count", "next", "previous", "results"})
        self.assertEqual([listing["id"] for listing in body["results"]], [str(hidden.pk), str(older.pk)])

    def test_my_listings_come_in_pages(self) -> None:
        """page_size=1 gives one listing and a link to the next page."""
        for _number in range(2):
            create_listing(owner=self.landlord)
        body = self.client.get("/api/v1/listings/my/", {"page_size": 1}, **bearer(self.landlord)).json()
        self.assertEqual((body["count"], len(body["results"])), (2, 1))
        self.assertTrue(body["next"].endswith("/api/v1/listings/my/?page=2&page_size=1"))

    def test_my_listings_need_a_landlord(self) -> None:
        """Without login 401; a tenant 403."""
        self.assertEqual(self.client.get("/api/v1/listings/my/").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/listings/my/", **bearer(self.tenant)).status_code, 403)

    def test_my_query_count_does_not_depend_on_listing_count(self) -> None:
        """A page with 3 and a page with 6 own listings make the same number of queries."""
        def add_listings(count: int) -> None:
            for _number in range(count):
                create_listing(owner=self.landlord, address=create_address())

        def count_queries() -> int:
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get("/api/v1/listings/my/", **bearer(self.landlord))
            self.assertEqual(response.status_code, 200)
            return len(queries)

        add_listings(3)
        queries = count_queries()
        add_listings(3)
        with self.assertNumQueries(queries):
            response = self.client.get("/api/v1/listings/my/", **bearer(self.landlord))
        self.assertEqual(len(response.json()["results"]), 6)


class UnknownListingTests(ListingWriteTestCase):
    """An unknown pk on edit and delete: 404 listing_not_found for the landlord."""

    def test_unknown_listing_is_404(self) -> None:
        """PATCH and DELETE of a pk nobody has: the same 404 as GET."""
        url = f"/api/v1/listings/{uuid.uuid4()}/"
        for method in ("patch", "delete"):
            with self.subTest(method=method), self.assertLogs("apps.common.errors", "WARNING"):
                response = getattr(self.client, method)(url, {}, format="json", **bearer(self.landlord))
                self.assertEqual((response.status_code, response.json()), (404, NOT_FOUND))
