"""Tests of the booking API: a new booking and its rules in order, my and incoming bookings, one booking."""

import uuid
from datetime import timedelta
from typing import Any

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.common.tests.factories import (
    bearer,
    create_booking,
    create_landlord,
    create_listing,
    create_review,
    create_tenant,
    create_user,
)
from apps.listings.models import Listing
from apps.reviews.constants import REVIEW_WINDOW_DAYS
from apps.reviews.repositories import ReviewRepository
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User


def day(offset: int) -> str:
    """Return the date offset days from today as an ISO string."""
    return (timezone.localdate() + timedelta(days=offset)).isoformat()


class BookingApiTestCase(TestCase):
    """The common start: landlords, tenants, a person with both roles and listings of every kind."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create the people and the listings; the main listing costs 80 a night and takes DEFAULT_MAX_GUESTS guests."""
        cls.landlord = create_landlord()
        cls.other_landlord = create_landlord("other@example.com")
        cls.tenant = create_tenant()
        cls.other_tenant = create_tenant("other.tenant@example.com")
        cls.both = create_user("both@example.com", LANDLORD_GROUP, TENANT_GROUP, landlord_verified_at=timezone.now())
        cls.listing = create_listing(owner=cls.landlord)
        cls.other_listing = create_listing(owner=cls.other_landlord)
        cls.both_listing = create_listing(owner=cls.both)
        cls.hidden = create_listing(owner=cls.landlord, is_active=False)
        cls.unverified = create_listing(owner=create_user("new@example.com", LANDLORD_GROUP))

    def book(self, user: User, listing: Any = None, start_in: int = 10, nights: int = 3, **extra: Any) -> Any:
        """Send POST bookings/ as this user: check-in start_in days from today, for nights nights."""
        data = {"listing": str((listing or self.listing).pk), "start_date": day(start_in),
                "end_date": day(start_in + nights), **extra}
        return self.client.post("/api/v1/bookings/", data, format="json", **bearer(user))

    def assert_error(self, response: Any, status: int, code: str) -> None:
        """Check the status and the code of an error answer."""
        self.assertEqual((response.status_code, response.json()["code"]), (status, code), response.json())


class BookingCreateTests(BookingApiTestCase):
    """POST bookings/: a tenant books a public listing of somebody else; every rule answers with its own code."""

    def test_tenant_books_listing(self) -> None:
        """201: a pending booking; the night price is the listing price, the sum is price times nights."""
        response = self.book(self.tenant)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual((body["status"], body["tenant_name"], body["listing"]),
                         ("pending", None, str(self.listing.pk)))
        self.assertEqual((body["price_per_night"], body["nights"], body["total_price"]), ("80.00", 3, "240.00"))

    def test_input_and_role_rules(self) -> None:
        """Rules that need no other bookings: each has its own status and code."""
        table = [
            # who, listing, extra input, status, code
            (self.tenant, self.unverified, {}, 404, "listing_not_found"),
            (self.both, self.both_listing, {}, 403, "own_listing"),
            (self.landlord, self.other_listing, {}, 403, "permission_denied"),
            (self.tenant, self.hidden, {}, 404, "listing_not_found"),
            (self.tenant, self.listing, {"guests": 5}, 400, "invalid"),
            (self.tenant, self.listing, {"start_date": day(-1)}, 400, "invalid"),
        ]
        with self.assertLogs("apps.common.errors", "WARNING"):
            for user, listing, extra, status, code in table:
                with self.subTest(user=user.email, extra=extra):
                    self.assert_error(self.book(user, listing, **extra), status, code)
        self.assertFalse(Booking.objects.exists())

    def test_error_fields_of_input_rules(self) -> None:
        """Too many guests, a check-in in the past, check-out not after check-in: the error lies under its field."""
        table = [({"guests": 5}, "guests"), ({"start_date": day(-1)}, "start_date"),
                 ({"end_date": day(10)}, "end_date")]
        for extra, field in table:
            with self.subTest(field=field):
                self.assertEqual(list(self.book(self.tenant, **extra).json()["fields"]), [field])

    def test_booking_answers_like_the_catalog(self) -> None:
        """A listing the catalog does not show is 404 listing_not_found for a booking too, before its guest limit."""
        turned_off = create_user("off@example.com", LANDLORD_GROUP, landlord_verified_at=timezone.now(),
                                 is_active=False)
        no_role = create_user("norole@example.com", TENANT_GROUP, landlord_verified_at=timezone.now())
        deleted = create_listing(owner=self.landlord)
        deleted.delete()
        unknown = Listing(pk=uuid.uuid4())
        listings = {"hidden": self.hidden, "deleted": deleted, "unverified owner": self.unverified,
                    "turned off owner": create_listing(owner=turned_off),
                    "owner without role": create_listing(owner=no_role), "unknown": unknown}
        # more guests than any of these listings takes: a 400 on guests would mean the listing was found
        guests = self.listing.max_guests + 1
        with self.assertLogs("apps.common.errors", "WARNING"):
            for kind, listing in listings.items():
                with self.subTest(kind=kind):
                    catalog = self.client.get(f"/api/v1/listings/{listing.pk}/")
                    response = self.book(self.tenant, listing, guests=guests)
                    self.assertEqual((response.status_code, response.json()), (catalog.status_code, catalog.json()))
                    self.assert_error(response, 404, "listing_not_found")
        self.assertFalse(Booking.objects.exists())

    def test_without_login_is_401(self) -> None:
        """No token: 401 not_authenticated."""
        response = self.client.post("/api/v1/bookings/", {}, format="json")
        self.assert_error(response, 401, "not_authenticated")

    def test_pending_limit(self) -> None:
        """Three requests waiting for an answer: the fourth is 409 pending_limit_reached; another tenant may book."""
        for start_in in (20, 30, 40):
            create_booking(self.other_listing, self.tenant, start_in=start_in)
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.book(self.tenant), 409, "pending_limit_reached")
        self.assertEqual(self.book(self.other_tenant).status_code, 201)

    def test_confirmed_bookings_do_not_count_into_limit(self) -> None:
        """Only pending requests count: with three confirmed bookings a new one is 201."""
        for start_in in (20, 30, 40):
            create_booking(self.other_listing, self.tenant, start_in=start_in, status=BookingStatus.CONFIRMED)
        self.assertEqual(self.book(self.tenant).status_code, 201)

    def test_rules_run_in_order(self) -> None:
        """When several rules fail, the first one in the order answers: 404, 403, limit 409, dates 409."""
        for start_in in (20, 30, 40):
            create_booking(self.other_listing, self.tenant, start_in=start_in)
            create_booking(self.other_listing, self.both, start_in=start_in + 100)
        create_booking(self.listing, self.other_tenant, status=BookingStatus.CONFIRMED)
        table = [
            # several rules fail; the expected answer is the first one of them
            (self.tenant, self.unverified, 404, "listing_not_found"),  # unverified + limit
            (self.both, self.both_listing, 403, "own_listing"),  # own + limit
            (self.tenant, self.listing, 409, "pending_limit_reached"),  # limit + taken dates
            (self.other_landlord, self.listing, 403, "permission_denied"),  # no tenant role + taken dates
        ]
        with self.assertLogs("apps.common.errors", "WARNING"):
            for user, listing, status, code in table:
                with self.subTest(user=user.email, code=code):
                    self.assert_error(self.book(user, listing), status, code)

    def test_overlap_at_the_edges(self) -> None:
        """Booked days 10-13: overlaps are 409; check-in on the check-out day and check-out on the check-in day fit."""
        create_booking(self.listing, self.other_tenant, start_in=10, nights=3, status=BookingStatus.CONFIRMED)
        table = [((10, 3), 409), ((8, 3), 409), ((12, 5), 409), ((11, 1), 409), ((9, 5), 409), ((13, 2), 201),
                 ((7, 3), 201)]
        with self.assertLogs("apps.common.errors", "WARNING"):
            for (start_in, nights), status in table:
                with self.subTest(start_in=start_in, nights=nights):
                    response = self.book(self.tenant, start_in=start_in, nights=nights)
                    self.assertEqual(response.status_code, status)
                    if status == 409:
                        self.assertEqual(response.json()["code"], "dates_unavailable")

    def test_finished_bookings_do_not_hold_dates(self) -> None:
        """A rejected, cancelled or expired booking on the same dates does not hold them."""
        for status in (BookingStatus.REJECTED, BookingStatus.CANCELLED, BookingStatus.EXPIRED):
            with self.subTest(status=status):
                listing = create_listing(owner=self.landlord)
                create_booking(listing, self.other_tenant, status=status)
                self.assertEqual(self.book(self.tenant, listing).status_code, 201)

    def test_stale_request_holds_neither_dates_nor_limit(self) -> None:
        """A request whose check-in day has passed without an answer: its dates are free, it is not in the limit."""
        for start_in in (-1, -2, -3):
            create_booking(self.other_listing, self.tenant, start_in=start_in)
        create_booking(self.listing, self.other_tenant, start_in=-1, nights=5)
        self.assertEqual(self.book(self.tenant, start_in=0, nights=2).status_code, 201)

    def test_night_price_stays_after_price_change(self) -> None:
        """The landlord raises the price: the booking keeps the night price it was made with."""
        booking_id = self.book(self.tenant).json()["id"]
        self.client.patch(f"/api/v1/listings/{self.listing.pk}/", {"price": "120.00"}, format="json",
                          **bearer(self.landlord))
        body = self.client.get(f"/api/v1/bookings/{booking_id}/", **bearer(self.tenant)).json()
        self.assertEqual((body["price_per_night"], body["total_price"]), ("80.00", "240.00"))
        self.assertEqual(self.book(self.other_tenant, start_in=50).json()["price_per_night"], "120.00")


class BookingListTests(BookingApiTestCase):
    """GET bookings/ and bookings/incoming/: my bookings and the bookings of my listings, in pages, ?state=."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Bookings of the tenant in four statuses, one of another tenant, one on another landlord's listing."""
        super().setUpTestData()
        cls.pending = create_booking(cls.listing, cls.tenant, start_in=40)
        cls.confirmed = create_booking(cls.listing, cls.tenant, start_in=30, status=BookingStatus.CONFIRMED)
        cls.completed = create_booking(cls.listing, cls.tenant, start_in=-20, status=BookingStatus.COMPLETED)
        cls.cancelled = create_booking(cls.listing, cls.tenant, start_in=20, status=BookingStatus.CANCELLED)
        cls.of_other = create_booking(cls.listing, cls.other_tenant, start_in=50)
        cls.elsewhere = create_booking(cls.other_listing, cls.tenant, start_in=60)

    def ids(self, url: str, user: User, **params: Any) -> list[str]:
        """Request a list as this user and return the booking ids in the order of the answer."""
        response = self.client.get(url, params, **bearer(user))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(set(response.json()), {"count", "next", "previous", "results"})
        return [booking["id"] for booking in response.json()["results"]]

    def test_my_bookings_by_state(self) -> None:
        """Only my bookings, the latest check-in first; active is pending and confirmed, completed is completed."""
        def ids_of(*bookings: Booking) -> list[str]:
            return [str(booking.pk) for booking in bookings]

        table = [
            ({}, ids_of(self.elsewhere, self.pending, self.confirmed, self.cancelled, self.completed)),
            ({"state": "active"}, ids_of(self.elsewhere, self.pending, self.confirmed)),
            ({"state": "completed"}, ids_of(self.completed)),
        ]
        for params, expected in table:
            with self.subTest(**params):
                self.assertEqual(self.ids("/api/v1/bookings/", self.tenant, **params), expected)

    def test_incoming_are_bookings_of_my_listings(self) -> None:
        """The landlord sees the bookings of his listings from every tenant, not those of another landlord."""
        incoming = self.ids("/api/v1/bookings/incoming/", self.landlord)
        expected = {self.of_other, self.pending, self.confirmed, self.cancelled, self.completed}
        self.assertEqual(set(incoming), {str(booking.pk) for booking in expected})
        self.assertEqual(self.ids("/api/v1/bookings/incoming/", self.landlord, state="completed"),
                         [str(self.completed.pk)])
        self.assertEqual(self.ids("/api/v1/bookings/incoming/", self.other_landlord), [str(self.elsewhere.pk)])

    def test_incoming_waiting_requests_come_first(self) -> None:
        """Waiting requests in the order they came, then the latest check-in; a stale request is not waiting."""
        stale = create_booking(self.listing, self.tenant, start_in=-5)
        expected = [self.pending, self.of_other, self.confirmed, self.cancelled, stale, self.completed]
        self.assertEqual(self.ids("/api/v1/bookings/incoming/", self.landlord), [str(b.pk) for b in expected])

    def test_incoming_by_listing(self) -> None:
        """?listing= leaves the bookings of one own listing, also a deleted one; another's and an unknown one: empty."""
        second = create_listing(owner=self.landlord)
        waiting = create_booking(second, self.tenant, start_in=70)
        stayed = create_booking(second, self.tenant, start_in=-20, status=BookingStatus.COMPLETED)
        deleted = create_listing(owner=self.landlord)
        old = create_booking(deleted, self.tenant, start_in=-30, status=BookingStatus.COMPLETED)
        deleted.delete()
        table = [
            ({"listing": second.pk}, [waiting, stayed]),
            ({"listing": second.pk, "state": "active"}, [waiting]),
            ({"listing": second.pk, "state": "completed"}, [stayed]),
            ({"listing": deleted.pk}, [old]),
            ({"listing": self.other_listing.pk}, []),
            ({"listing": uuid.uuid4()}, []),
        ]
        for params, expected in table:
            with self.subTest(**params):
                self.assertEqual(self.ids("/api/v1/bookings/incoming/", self.landlord, **params),
                                 [str(booking.pk) for booking in expected])

    def test_incoming_listing_must_be_a_uuid(self) -> None:
        """?listing= that is not a UUID: 400 invalid with fields.listing."""
        response = self.client.get("/api/v1/bookings/incoming/", {"listing": "flat"}, **bearer(self.landlord))
        self.assert_error(response, 400, "invalid")
        self.assertEqual(list(response.json()["fields"]), ["listing"])

    def test_my_bookings_have_no_listing_parameter(self) -> None:
        """?listing= belongs to incoming only: bookings/ answers with all bookings of the tenant."""
        self.assertEqual(len(self.ids("/api/v1/bookings/", self.tenant, listing=self.other_listing.pk)), 5)

    def test_unknown_state_is_400(self) -> None:
        """?state= with an unknown value: 400 invalid with fields.state, on both lists."""
        for url in ("/api/v1/bookings/", "/api/v1/bookings/incoming/"):
            with self.subTest(url=url):
                response = self.client.get(url, {"state": "future"}, **bearer(self.landlord))
                self.assert_error(response, 400, "invalid")
                self.assertEqual(list(response.json()["fields"]), ["state"])

    def test_who_may_read_the_lists(self) -> None:
        """Without login both lists are 401; incoming needs a landlord: a tenant gets 403."""
        self.assertEqual(self.client.get("/api/v1/bookings/").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/bookings/incoming/").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/bookings/incoming/", **bearer(self.tenant)).status_code, 403)
        self.assertEqual(self.ids("/api/v1/bookings/", self.landlord), [])

    def test_lists_come_in_pages(self) -> None:
        """page_size=2 gives two bookings and a link to the next page."""
        body = self.client.get("/api/v1/bookings/", {"page_size": 2}, **bearer(self.tenant)).json()
        self.assertEqual((body["count"], len(body["results"])), (5, 2))
        self.assertIsNotNone(body["next"])

    def test_list_query_count_does_not_depend_on_booking_count(self) -> None:
        """N and 2N bookings on N listings cost the same number of queries, in both lists."""
        def add_bookings(count: int) -> None:
            # confirmed: the answer names the tenant, so the tenant of every booking is read too
            for _number in range(count):
                create_booking(create_listing(owner=self.landlord), self.tenant, status=BookingStatus.CONFIRMED)

        def count_queries(url: str) -> int:
            with CaptureQueriesContext(connection) as queries:
                self.client.get(url, **bearer(self.landlord if "incoming" in url else self.tenant))
            return len(queries)

        for url in ("/api/v1/bookings/", "/api/v1/bookings/incoming/"):
            with self.subTest(url=url):
                add_bookings(3)
                queries = count_queries(url)
                add_bookings(3)
                self.assertEqual(count_queries(url), queries)


class BookingDetailTests(BookingApiTestCase):
    """GET bookings/{pk}/: the card of the booking for its two sides."""

    @classmethod
    def setUpTestData(cls) -> None:
        """A booking the landlord has cancelled with a reason."""
        super().setUpTestData()
        cls.booking = create_booking(cls.listing, cls.tenant, status=BookingStatus.CANCELLED,
                                     cancellation_reason="Water damage")

    def get(self, user: User | None, booking_id: Any = None) -> Any:
        """Request the card as this user, or without login."""
        return self.client.get(f"/api/v1/bookings/{booking_id or self.booking.pk}/", **(bearer(user) if user else {}))

    def test_sides_see_the_card(self) -> None:
        """The tenant and the landlord: 200 with night price, nights, sum, cancellation time and reason."""
        for user in (self.tenant, self.landlord):
            with self.subTest(user=user.email):
                body = self.get(user).json()
                self.assertEqual((body["price_per_night"], body["nights"], body["total_price"], body["status"]),
                                 ("80.00", 3, "240.00", "cancelled"))
                self.assertEqual(body["cancellation_reason"], "Water damage")
                self.assertIsNotNone(body["cancelled_at"])

    def test_others_get_403_and_unknown_404(self) -> None:
        """Another tenant or landlord 403 not_your_booking; an unknown pk 404; without login 401."""
        for user in (self.other_tenant, self.other_landlord):
            with self.subTest(user=user.email):
                self.assert_error(self.get(user), 403, "not_your_booking")
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.get(self.tenant, uuid.uuid4()), 404, "booking_not_found")
        self.assert_error(self.get(None), 401, "not_authenticated")

    def test_booking_is_not_edited_here(self) -> None:
        """PUT, PATCH and DELETE of a booking do not exist: 405."""
        url = f"/api/v1/bookings/{self.booking.pk}/"
        for method in ("put", "patch", "delete"):
            with self.subTest(method=method):
                response = getattr(self.client, method)(url, {}, format="json", **bearer(self.tenant))
                self.assert_error(response, 405, "method_not_allowed")


class BookingReviewTests(BookingApiTestCase):
    """The review field of a booking: its tenant sees their own live review or null, nobody else gets the field."""

    def test_tenant_sees_the_live_review_in_every_answer(self) -> None:
        """Null before the review and after its deletion; the list and the card show the same four fields."""
        stay = create_booking(self.listing, self.tenant, start_in=-5, nights=2, status=BookingStatus.COMPLETED)

        def shown() -> list[Any]:
            """Return the review field of the list and of the card."""
            auth = bearer(self.tenant)
            return [self.client.get("/api/v1/bookings/", **auth).json()["results"][0]["review"],
                    self.client.get(f"/api/v1/bookings/{stay.pk}/", **auth).json()["review"]]

        self.assertEqual(shown(), [None, None])
        review = create_review(stay, rating=4, comment="Тихо")
        expected = {"id": str(review.pk), "rating": 4, "comment": "Тихо", "edited_at": None}
        self.assertEqual(shown(), [expected, expected])
        review.delete()
        self.assertEqual(shown(), [None, None])
        second = create_review(stay, rating=2)
        self.assertEqual([item["id"] for item in shown()], [str(second.pk)] * 2)

    def test_new_and_cancelled_booking_come_with_the_field(self) -> None:
        """The answers to the tenant's own actions have the same fields as the card."""
        created = self.book(self.tenant).json()
        cancelled = self.client.post(f"/api/v1/bookings/{created['id']}/cancel/", {}, format="json",
                                     **bearer(self.tenant)).json()
        self.assertEqual([(answer["review"], answer["can_review"]) for answer in (created, cancelled)],
                         [(None, False)] * 2)

    def test_landlord_does_not_get_the_field(self) -> None:
        """The owner of the listing has no such key: in the list, the card and the answer to an action."""
        create_review(create_booking(self.listing, self.tenant, start_in=-5, nights=2, status=BookingStatus.COMPLETED))
        waiting = create_booking(self.listing, self.tenant, start_in=10, nights=2)
        auth = bearer(self.landlord)
        answers = [*self.client.get("/api/v1/bookings/incoming/", **auth).json()["results"],
                   self.client.get(f"/api/v1/bookings/{waiting.pk}/", **auth).json(),
                   self.client.post(f"/api/v1/bookings/{waiting.pk}/confirm/", **auth).json()]
        self.assertEqual([("review" in answer, "can_review" in answer, answer["listing"]) for answer in answers],
                         [(False, False, str(self.listing.pk))] * 4)

    def test_person_with_both_roles_sees_only_their_own_reviews(self) -> None:
        """A landlord who is a tenant too gets the field for the stays of their own, not for those of the guests."""
        create_booking(self.listing, self.both, start_in=-5, nights=2, status=BookingStatus.COMPLETED)
        create_booking(self.both_listing, self.tenant, start_in=-5, nights=2, status=BookingStatus.COMPLETED)
        auth = bearer(self.both)
        self.assertEqual(["review" in self.client.get(f"/api/v1/bookings/{part}", **auth).json()["results"][0]
                          for part in ("", "incoming/")], [True, False])

    def test_can_review_tells_what_a_new_review_gets(self) -> None:
        """In the list and on the card can_review is true exactly when POST reviews/ answers 201."""
        def stay(end_in: int, status: str = BookingStatus.COMPLETED, tenant: User = self.tenant) -> Booking:
            """Create a two-night booking with check-out end_in days from today."""
            return create_booking(self.listing, tenant, start_in=end_in - 2, nights=2, status=status)

        reviewed, deleted, moderated = stay(-6), stay(-9), stay(-12)
        create_review(reviewed)
        create_review(deleted).delete()
        ReviewRepository().soft_delete(create_review(moderated), by_moderator=True)
        no_role = create_user("norole@example.com")
        table = {
            "request": (stay(12, BookingStatus.PENDING), 409),
            "going on": (stay(1, BookingStatus.CONFIRMED), 409),
            "over today": (stay(0, BookingStatus.CONFIRMED), 201),
            "completed": (stay(-3), 201),
            "cancelled": (stay(-15, BookingStatus.CANCELLED), 409),
            "last day of the window": (stay(-REVIEW_WINDOW_DAYS), 201),
            "window closed": (stay(-REVIEW_WINDOW_DAYS - 1), 409),
            "reviewed": (reviewed, 409),
            "deleted by the tenant": (deleted, 201),
            "deleted by a moderator": (moderated, 409),
            "tenant without the role": (stay(-18, tenant=no_role), 403),
        }
        with self.assertLogs("apps.common.errors", "WARNING"):
            for name, (booking, status) in table.items():
                with self.subTest(name):
                    auth = bearer(booking.tenant)
                    page = self.client.get("/api/v1/bookings/?page_size=50", **auth).json()["results"]
                    card = self.client.get(f"/api/v1/bookings/{booking.pk}/", **auth).json()
                    shown = [item["can_review"] for item in (*page, card) if item["id"] == str(booking.pk)]
                    answer = self.client.post("/api/v1/reviews/", {"booking": str(booking.pk), "rating": 5},
                                              format="json", **auth)
                    self.assertEqual((answer.status_code, shown), (status, [status == 201] * 2))

    def test_reviews_of_a_page_take_no_query_per_booking(self) -> None:
        """Three stays with a review and three without one need as many queries as one of each."""
        counts = []
        for index in range(3):
            create_review(create_booking(self.listing, self.tenant, start_in=-5 - 5 * index, nights=2,
                                         status=BookingStatus.COMPLETED))
            create_booking(self.listing, self.tenant, start_in=-25 - 5 * index, nights=2,
                           status=BookingStatus.COMPLETED)
            with CaptureQueriesContext(connection) as queries:
                self.client.get("/api/v1/bookings/", **bearer(self.tenant))
            counts.append(len(queries))
        self.assertEqual(counts, counts[:1] * 3)
