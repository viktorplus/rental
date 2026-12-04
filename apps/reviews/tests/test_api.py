"""Tests of the review API: a new review and its codes in order, one edit, one deletion, reviews and rating."""

import uuid
from typing import Any
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.common.tests.factories import (
    bearer,
    create_address,
    create_booking,
    create_landlord,
    create_listing,
    create_review,
    create_tenant,
)
from apps.listings.models import Listing
from apps.reviews.constants import REVIEW_WINDOW_DAYS
from apps.reviews.errors import ReviewEditNotAllowedError, ReviewNotFoundError
from apps.reviews.models import Review
from apps.reviews.services import ReviewService
from apps.users.models import User

# Check-in of a three-night stay whose review window had its last day yesterday.
CLOSED = -REVIEW_WINDOW_DAYS - 4


class ReviewApiTestCase(TestCase):
    """The common start: a landlord with a public listing, two tenants and helpers for stays and requests."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create the people and the listing."""
        cls.landlord = create_landlord()
        cls.tenant = create_tenant()
        cls.other_tenant = create_tenant("other.tenant@example.com")
        cls.listing = create_listing(owner=cls.landlord)

    def stay(self, tenant: User | None = None, start_in: int = -10, nights: int = 3,
             status: str = BookingStatus.COMPLETED, listing: Listing | None = None) -> Booking:
        """Create a booking of the tenant (the main one by default) that ended start_in + nights days from today."""
        return create_booking(listing or self.listing, tenant or self.tenant, start_in=start_in, nights=nights,
                              status=status)

    def post(self, user: User | None, booking: Any, **data: Any) -> Any:
        """Send POST reviews/ as this user (None: without login)."""
        body = {"booking": str(booking.pk if isinstance(booking, Booking) else booking), "rating": 5, **data}
        return self.client.post("/api/v1/reviews/", body, format="json", **(bearer(user) if user else {}))

    def patch(self, user: User | None, review: Review, **data: Any) -> Any:
        """Send PATCH reviews/{pk}/ as this user."""
        return self.client.patch(f"/api/v1/reviews/{review.pk}/", data, format="json",
                                 **(bearer(user) if user else {}))

    def delete(self, user: User | None, review: Review) -> Any:
        """Send DELETE reviews/{pk}/ as this user."""
        return self.client.delete(f"/api/v1/reviews/{review.pk}/", **(bearer(user) if user else {}))

    def assert_error(self, response: Any, status: int, code: str) -> None:
        """Check the status and the code of an error answer."""
        self.assertEqual((response.status_code, response.json()["code"]), (status, code), response.json())


class ReviewCreateTests(ReviewApiTestCase):
    """POST reviews/: the tenant reviews his own stay that is over, within REVIEW_WINDOW_DAYS days after check-out."""

    def test_tenant_reviews_finished_stay(self) -> None:
        """201: the review with the author's first name; it was never edited and belongs to this listing."""
        response = self.post(self.tenant, self.stay(), comment="Quiet and clean.")
        self.assertEqual(response.status_code, 201, response.json())
        body = response.json()
        self.assertEqual((body["author"], body["rating"], body["comment"]), ("Test", 5, "Quiet and clean."))
        self.assertEqual((body["edited_at"], body["previous_listing"]), (None, False))

    def test_window_is_check_out_day_through_day_60(self) -> None:
        """Check-out today and REVIEW_WINDOW_DAYS days ago may be reviewed; a confirmed stay that is over too."""
        last_day = -REVIEW_WINDOW_DAYS - 3
        for start_in, nights, status in ((-3, 3, BookingStatus.COMPLETED), (last_day, 3, BookingStatus.COMPLETED),
                                         (-5, 2, BookingStatus.CONFIRMED)):
            with self.subTest(start_in=start_in, status=status):
                self.assertEqual(self.post(self.tenant, self.stay(start_in=start_in, nights=nights,
                                                                  status=status)).status_code, 201)

    def test_codes_in_order(self) -> None:
        """Unknown 404, another tenant's 403 in any state, then the own stay: not over, window closed, twice: 409."""
        reviewed = self.stay(start_in=-20)
        create_review(reviewed)
        table = [
            # booking, status code, code; whose booking it is is checked before its state, so a booking of another
            # tenant tells nothing about its status or dates
            (uuid.uuid4(), 404, "booking_not_found"),
            (self.stay(self.other_tenant, start_in=5, status=BookingStatus.PENDING), 403, "not_your_booking"),
            (self.stay(self.other_tenant, start_in=5, status=BookingStatus.CONFIRMED), 403, "not_your_booking"),
            (self.stay(self.other_tenant, start_in=-30, status=BookingStatus.CANCELLED), 403, "not_your_booking"),
            (self.stay(self.other_tenant, start_in=CLOSED), 403, "not_your_booking"),
            (self.stay(self.other_tenant), 403, "not_your_booking"),
            (self.stay(start_in=5, status=BookingStatus.CONFIRMED), 409, "review_not_allowed"),
            (self.stay(start_in=-1, status=BookingStatus.CONFIRMED), 409, "review_not_allowed"),
            (self.stay(start_in=-30, status=BookingStatus.CANCELLED), 409, "review_not_allowed"),
            (self.stay(start_in=CLOSED), 409, "review_window_closed"),
            (reviewed, 409, "review_exists"),
        ]
        with self.assertLogs("apps.common.errors", "WARNING"):
            for booking, status, code in table:
                with self.subTest(code=code, booking=getattr(booking, "start_date", booking)):
                    self.assert_error(self.post(self.tenant, booking), status, code)
        self.assertEqual(Review.objects.count(), 1)

    def test_second_review_of_the_same_moment_is_409(self) -> None:
        """Both requests have passed the rules before either is saved: the unique index gives 409 review_exists."""
        booking = self.stay()
        create_review(booking)
        with (mock.patch("apps.reviews.models.review.new_review_error", return_value=None),
              self.assertLogs("apps.common.errors", "WARNING")):
            self.assert_error(self.post(self.tenant, booking), 409, "review_exists")

    def test_booking_that_is_not_a_uuid_is_400(self) -> None:
        """A booking value that is not a UUID: 400 invalid with fields.booking."""
        response = self.client.post("/api/v1/reviews/", {"booking": "42", "rating": 5}, format="json",
                                    **bearer(self.tenant))
        self.assert_error(response, 400, "invalid")
        self.assertEqual(list(response.json()["fields"]), ["booking"])

    def test_who_may_write(self) -> None:
        """Without login 401; a landlord without the tenant role 403 permission_denied."""
        booking = self.stay()
        self.assert_error(self.post(None, booking), 401, "not_authenticated")
        self.assert_error(self.post(self.landlord, booking), 403, "permission_denied")

    def test_rating_out_of_range_is_400(self) -> None:
        """A rating of 0 or 6: 400 invalid with fields.rating."""
        for rating in (0, 6):
            with self.subTest(rating=rating):
                response = self.post(self.tenant, self.stay(), rating=rating)
                self.assert_error(response, 400, "invalid")
                self.assertEqual(list(response.json()["fields"]), ["rating"])

    def test_constraint_without_field_validator_is_400(self) -> None:
        """The rating validators are gone, its CHECK stays: the model check of the service answers 400, not 500.

        Django keeps Field.validators as a cached_property: its value lives in the field's __dict__, so
        mock.patch.dict over that __dict__ takes the validators away for this test and puts them back after.
        """
        rating = Review._meta.get_field("rating")
        with mock.patch.dict(rating.__dict__, {"validators": []}):
            response = self.post(self.tenant, self.stay(), rating=0)
        self.assert_error(response, 400, "invalid")
        self.assertEqual(response.json()["fields"], {
            "non_field_errors": ["Constraint “review_rating_range” is violated."],
        })
        self.assertFalse(Review.objects.exists())


class ReviewEditDeleteTests(ReviewApiTestCase):
    """PATCH and DELETE reviews/{pk}/: once each, within the window, by the author only."""

    def test_author_edits_once(self) -> None:
        """200 with the new rating and edited_at set by the service; a second edit 409 review_edit_not_allowed."""
        review = create_review(self.stay(), rating=3)
        response = self.patch(self.tenant, review, rating=4, comment="Better than I thought.")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual((response.json()["rating"], response.json()["comment"]), (4, "Better than I thought."))
        self.assertIsNotNone(response.json()["edited_at"])
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.patch(self.tenant, review, rating=5), 409, "review_edit_not_allowed")

    def test_empty_edit_does_not_use_up_the_edit(self) -> None:
        """PATCH without fields: 200, the review is not marked as edited and the real edit still passes."""
        review = create_review(self.stay(), rating=3)
        response = self.patch(self.tenant, review)
        self.assertEqual((response.status_code, response.json()["edited_at"]), (200, None))
        self.assertEqual(self.patch(self.tenant, review, rating=4).status_code, 200)

    def test_review_read_before_another_change_is_checked_again(self) -> None:
        """Two requests read the review at the same moment: the second edit or deletion sees what the first has done."""
        service = ReviewService()
        edited, deleted = create_review(self.stay()), create_review(self.stay(start_in=-20))
        stale_edited, stale_deleted = service.get_review(edited.pk), service.get_review(deleted.pk)
        service.edit_review(edited, {"rating": 2})
        service.delete_review(deleted)
        with self.assertRaises(ReviewEditNotAllowedError):
            service.edit_review(stale_edited, {"rating": 1})
        for change in (lambda: service.edit_review(stale_deleted, {"rating": 1}),
                       lambda: service.delete_review(stale_deleted)):
            with self.assertRaises(ReviewNotFoundError):
                change()

    def test_edit_then_delete_then_new_review_is_final(self) -> None:
        """Edit, delete, write again: the new review can be neither edited nor deleted."""
        booking = self.stay()
        review = create_review(booking)
        self.assertEqual(self.patch(self.tenant, review, rating=2).status_code, 200)
        self.assertEqual(self.delete(self.tenant, review).status_code, 204)
        response = self.post(self.tenant, booking, rating=4)
        self.assertEqual(response.status_code, 201)
        new = Review.objects.get(pk=response.json()["id"])
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.patch(self.tenant, new, rating=5), 409, "review_edit_not_allowed")
            self.assert_error(self.delete(self.tenant, new), 409, "review_delete_not_allowed")

    def test_delete_then_new_review_is_final(self) -> None:
        """Delete without an edit, write again: the new review is final as well; the deleted one is 404."""
        booking = self.stay()
        review = create_review(booking)
        self.assertEqual(self.delete(self.tenant, review).status_code, 204)
        new = Review.objects.get(pk=self.post(self.tenant, booking).json()["id"])
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.patch(self.tenant, new, rating=5), 409, "review_edit_not_allowed")
            self.assert_error(self.delete(self.tenant, new), 409, "review_delete_not_allowed")
            self.assert_error(self.patch(self.tenant, review, rating=5), 404, "not_found")

    def test_window_closed_for_edit_and_delete(self) -> None:
        """Check-out more than REVIEW_WINDOW_DAYS days ago: edit and delete are 409 review_window_closed."""
        review = create_review(self.stay(start_in=CLOSED))
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.patch(self.tenant, review, rating=1), 409, "review_window_closed")
            self.assert_error(self.delete(self.tenant, review), 409, "review_window_closed")

    def test_who_may_edit_and_delete(self) -> None:
        """Another tenant or the landlord 403 not_your_review, no login 401, unknown 404."""
        review = create_review(self.stay())
        for send in (self.patch, self.delete):
            with self.subTest(method=send.__name__):
                self.assert_error(send(self.other_tenant, review), 403, "not_your_review")
                self.assert_error(send(self.landlord, review), 403, "not_your_review")
                self.assert_error(send(None, review), 401, "not_authenticated")
                with self.assertLogs("apps.common.errors", "WARNING"):
                    self.assert_error(send(self.tenant, Review(pk=uuid.uuid4())), 404, "not_found")
        review.refresh_from_db()
        self.assertIsNone(review.edited_at)

    def test_put_is_405(self) -> None:
        """A whole review is not replaced: PUT 405 method_not_allowed."""
        review = create_review(self.stay())
        response = self.client.put(f"/api/v1/reviews/{review.pk}/", {"rating": 1}, format="json",
                                   **bearer(self.tenant))
        self.assert_error(response, 405, "method_not_allowed")


class ListingReviewsTests(ReviewApiTestCase):
    """GET listings/{pk}/reviews/ and the rating in the listing card: by the pair full address + owner."""

    @classmethod
    def setUpTestData(cls) -> None:
        """An earlier listing of the same owner at the same address, deleted; another owner's listing elsewhere."""
        super().setUpTestData()
        cls.address = create_address(apartment="3")
        cls.old = create_listing(owner=cls.landlord, address=cls.address, title="Old")

    def reviews(self, listing: Listing, user: User | None = None, **params: Any) -> Any:
        """Request the reviews of the listing."""
        return self.client.get(f"/api/v1/listings/{listing.pk}/reviews/", params, **(bearer(user) if user else {}))

    def card(self, listing: Listing) -> dict[str, Any]:
        """Request the listing card without login and return its body."""
        response = self.client.get(f"/api/v1/listings/{listing.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_card_tells_the_owner_it_is_theirs(self) -> None:
        """The card with the rating keeps is_mine: true for the owner, false for a tenant and without login."""
        for user, expected in ((self.landlord, True), (self.tenant, False), (None, False)):
            with self.subTest(user=user and user.email):
                response = self.client.get(f"/api/v1/listings/{self.listing.pk}/", **(bearer(user) if user else {}))
                self.assertIs(response.json()["is_mine"], expected)

    def test_reviews_of_the_pair_with_previous_listing_mark(self) -> None:
        """Reviews of the deleted earlier listing come too, marked previous_listing; another owner's do not."""
        old_review = create_review(self.stay(listing=self.old, start_in=-40), comment="Old")
        self.old.delete()
        new = create_listing(owner=self.landlord, address=self.address, title="New")
        new_review = create_review(self.stay(listing=new), comment="New")
        create_review(self.stay(start_in=-30), comment="Elsewhere")
        response = self.reviews(new)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), {"count", "next", "previous", "results"})
        marks = {review["id"]: review["previous_listing"] for review in body["results"]}
        self.assertEqual(marks, {str(new_review.pk): False, str(old_review.pk): True})

    def test_another_owner_at_the_same_address_starts_from_zero(self) -> None:
        """The address got a new owner: the reviews of the old one are not his."""
        create_review(self.stay(listing=self.old))
        self.old.delete()
        sold = create_listing(owner=create_landlord("buyer@example.com"), address=self.address)
        self.assertEqual(self.reviews(sold).json()["count"], 0)
        self.assertEqual(self.card(sold)["rating"], {"median": None, "distribution": dict.fromkeys("12345", 0),
                                                     "count": 0})

    def test_hidden_listing_reviews_are_404_to_others(self) -> None:
        """Another one's hidden listing: 404 listing_not_found; its owner sees the reviews."""
        hidden = create_listing(owner=self.landlord, is_active=False)
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.reviews(hidden), 404, "listing_not_found")
        self.assertEqual(self.reviews(hidden, self.landlord).status_code, 200)

    def test_rating_median_distribution_count(self) -> None:
        """No average: 5,5,5,1,1 has median 5; an even count takes the middle of two: 1,4,5,5 is 4.5."""
        table = [([5, 5, 5, 1, 1], 5, {"1": 2, "2": 0, "3": 0, "4": 0, "5": 3}),
                 ([1, 4, 5, 5], 4.5, {"1": 1, "2": 0, "3": 0, "4": 1, "5": 2})]
        for ratings, median, distribution in table:
            with self.subTest(ratings=ratings):
                listing = create_listing(owner=self.landlord)
                for number, rating in enumerate(ratings):
                    create_review(self.stay(listing=listing, start_in=-10 - 5 * number), rating=rating)
                self.assertEqual(self.card(listing)["rating"],
                                 {"median": median, "distribution": distribution, "count": len(ratings)})

    def test_rating_counts_earlier_listing_and_skips_deleted_reviews(self) -> None:
        """The card of the new listing counts the review of the earlier one; a deleted review does not count."""
        create_review(self.stay(listing=self.old, start_in=-40), rating=2)
        create_review(self.stay(listing=self.old, start_in=-30), rating=4).delete()
        self.old.delete()
        new = create_listing(owner=self.landlord, address=self.address)
        create_review(self.stay(listing=new), rating=4)
        card = self.card(new)
        self.assertEqual((card["rating"]["median"], card["rating"]["count"], card["reviews_count"]), (3, 2, 2))

    def test_catalog_orders_by_reviews_count(self) -> None:
        """reviews_count is in the catalog; ?ordering=reviews_count and -reviews_count sort by it."""
        self.old.delete()
        counts = {"none": 0, "two": 2, "one": 1}
        for title, count in counts.items():
            listing = create_listing(owner=self.landlord, title=title)
            for number in range(count):
                create_review(self.stay(listing=listing, start_in=-10 - 5 * number))
        for ordering, expected in (("-reviews_count", ["two", "one"]), ("reviews_count", ["one", "two"])):
            with self.subTest(ordering=ordering):
                results = self.client.get("/api/v1/listings/", {"ordering": ordering}).json()["results"]
                titles = [listing["title"] for listing in results]
                # Listings with no reviews tie at 0: only the two ends are compared.
                self.assertEqual(titles[:2] if ordering.startswith("-") else titles[-2:], expected)
                self.assertEqual({listing["title"]: listing["reviews_count"] for listing in results},
                                 {"Altbau in Mitte": 0, **counts})

    def test_query_count_does_not_depend_on_review_count(self) -> None:
        """The reviews list and the catalog cost the same number of queries for N and 2N reviews."""
        def add_reviews(count: int) -> None:
            for _number in range(count):
                listing = create_listing(owner=self.landlord)
                create_review(self.stay(create_tenant(f"t{uuid.uuid4().hex[:8]}@example.com"), listing=listing))
                create_review(self.stay(create_tenant(f"t{uuid.uuid4().hex[:8]}@example.com")))

        def count_queries(url: str) -> int:
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url, {"page_size": 50}).status_code, 200)
            return len(queries)

        for url in (f"/api/v1/listings/{self.listing.pk}/reviews/", "/api/v1/listings/"):
            with self.subTest(url=url):
                add_reviews(3)
                queries = count_queries(url)
                add_reviews(3)
                self.assertEqual(count_queries(url), queries)
