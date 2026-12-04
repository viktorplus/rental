"""Tests of the reviews admin: the booking hint and the list make no extra queries, checks, soft delete."""

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.common.tests.admin_helpers import autocomplete_query_count, changelist_query_count
from apps.common.tests.factories import bearer, create_booking, create_listing, create_user
from apps.reviews.models import Review
from apps.reviews.services import ReviewService
from apps.users.constants import LANDLORD_GROUP, MODERATOR_GROUP, TENANT_GROUP


class AdminTestCase(TestCase):
    """Common base: a superuser logged in, a listing and a tenant."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a superuser, a listing and a tenant."""
        cls.admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin",
                                                              last_name="User")
        cls.listing = create_listing()
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)

    def setUp(self) -> None:
        """Log in to the admin as the superuser."""
        self.client.force_login(self.admin)

    def completed_booking(self, start_in: int = -10) -> Booking:
        """Create a completed three-night booking of the tenant with check-in start_in days from today."""
        return create_booking(self.listing, self.tenant, start_in=start_in, nights=3, status=BookingStatus.COMPLETED)


class BookingAutocompleteQueryTests(AdminTestCase):
    """The booking search hint in the review form does not make a query for every row."""

    def add_bookings(self, count: int, offset: int) -> None:
        """Add a few bookings whose dates do not overlap."""
        for i in range(count):
            create_booking(self.listing, self.tenant, start_in=10 + (offset + i) * 5)

    def test_query_count_does_not_grow_with_rows(self) -> None:
        """The number of hint queries does not grow with the number of bookings."""
        self.add_bookings(2, offset=0)
        few = autocomplete_query_count(self.client, "reviews", "review", "booking")
        self.add_bookings(4, offset=2)
        many = autocomplete_query_count(self.client, "reviews", "review", "booking")
        self.assertEqual(few, many)


class ReviewChangelistQueryTests(AdminTestCase):
    """The review list does not make a query for every row."""

    def test_query_count_does_not_grow_with_rows(self) -> None:
        """The number of list queries does not grow with the number of reviews (list_select_related)."""
        owner = create_user("landlord@example.com", LANDLORD_GROUP)

        def add_reviews(count: int) -> None:
            """Add reviews of new completed bookings."""
            for _ in range(count):
                booking = create_booking(create_listing(owner=owner), self.tenant, start_in=-10, nights=3,
                                         status=BookingStatus.COMPLETED)
                Review.objects.create(booking=booking, rating=5)

        add_reviews(2)
        few = changelist_query_count(self.client, "reviews_review")
        add_reviews(4)
        many = changelist_query_count(self.client, "reviews_review")
        self.assertEqual(few, many)


class ReviewAddInAdminTests(AdminTestCase):
    """The admin form for a new review applies the model checks."""

    def post_review(self, booking: Booking) -> HttpResponse:
        """Send the new review form for this booking with rating 5."""
        return self.client.post(reverse("admin:reviews_review_add"), {"booking": booking.pk, "rating": 5})

    def test_pending_booking_is_rejected(self) -> None:
        """The form refuses a review of a pending booking and names the reason."""
        response = self.post_review(create_booking(self.listing, self.tenant, start_in=-5, nights=3))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Only a stay that is over can be reviewed")
        self.assertFalse(Review.objects.exists())

    def test_completed_booking_is_accepted(self) -> None:
        """The form accepts a review of a completed booking."""
        response = self.post_review(self.completed_booking(start_in=-5))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Review.objects.count(), 1)


class ReviewSoftDeleteAdminTests(AdminTestCase):
    """Deleted reviews stay visible in the admin and come back with the "restore" action."""

    def setUp(self) -> None:
        """Log in and create a deleted review of a completed booking."""
        super().setUp()
        self.booking = self.completed_booking()
        self.review = Review.objects.create(booking=self.booking, rating=5)
        self.review.delete()

    def listed(self, query: str = "") -> list[Review]:
        """Return the reviews the list page shows with these parameters."""
        response = self.client.get(reverse("admin:reviews_review_changelist") + query)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)

    def restore(self) -> HttpResponse:
        """Run the "restore" action on the deleted review and follow the redirect."""
        return self.client.post(reverse("admin:reviews_review_changelist"),
                                {"action": "restore", "_selected_action": [self.review.pk]}, follow=True)

    def test_deleted_review_is_listed_and_filtered(self) -> None:
        """The list shows the deleted review; the "deleted" filter keeps deleted reviews and hides live ones."""
        live = Review.objects.create(booking=self.completed_booking(start_in=-20), rating=4)
        self.assertEqual(set(self.listed()), {self.review, live})
        self.assertEqual(self.listed("?deleted_at__isempty=0"), [self.review])

    def test_restore_brings_review_back(self) -> None:
        """The "restore" action clears the deletion date."""
        self.assertContains(self.restore(), "Restored: 1")
        self.review.refresh_from_db()
        self.assertFalse(self.review.is_deleted)

    def test_restore_reports_live_review_of_same_booking(self) -> None:
        """While the booking has a live review, restoring the deleted one fails with a clear message."""
        Review.objects.create(booking=self.booking, rating=3)
        self.assertContains(self.restore(), "Not restored: this booking already has a live review")
        self.review.refresh_from_db()
        self.assertTrue(self.review.is_deleted)

    def test_edited_at_is_read_only(self) -> None:
        """The change form shows edited_at but has no input for it."""
        response = self.client.get(reverse("admin:reviews_review_change", args=[self.review.pk]))
        self.assertContains(response, "field-edited_at")
        self.assertNotContains(response, 'name="edited_at"')


class ReviewModerationTests(AdminTestCase):
    """After a moderator has deleted a review its booking takes no new one; after the tenant's own deletion it does."""

    def setUp(self) -> None:
        """Log in and create a review of a completed booking."""
        super().setUp()
        self.review = Review.objects.create(booking=self.completed_booking(), rating=1, comment="Spam")

    def moderate(self, action: str) -> None:
        """Run the action of the review list on the review."""
        self.client.post(reverse("admin:reviews_review_changelist"),
                         {"action": action, "_selected_action": [self.review.pk], "post": "yes"})

    def write_again(self) -> tuple[int, str | None]:
        """Send a new review of the booking as its tenant; return the status and the error code."""
        response = self.client.post("/api/v1/reviews/", {"booking": str(self.review.booking_id), "rating": 1},
                                    content_type="application/json", **bearer(self.tenant))
        return response.status_code, response.json().get("code")

    def test_no_new_review_after_a_deletion_in_the_admin(self) -> None:
        """Deleted on its page or in the list: the next review of the booking is 409 review_removed."""
        delete_page = reverse("admin:reviews_review_delete", args=[self.review.pk])
        for delete in (lambda: self.client.post(delete_page, {"post": "yes"}),
                       lambda: self.moderate("delete_selected")):
            delete()
            with self.assertLogs("apps.common.errors", "WARNING"):
                self.assertEqual(self.write_again(), (409, "review_removed"))
            self.moderate("restore")

    def test_own_deletion_after_a_restore_is_the_tenants(self) -> None:
        """The admin restores the review, the tenant deletes it: a new review is accepted."""
        self.moderate("delete_selected")
        self.moderate("restore")
        ReviewService().delete_review(self.review)
        self.assertEqual(self.write_again(), (201, None))

    def test_deleted_review_stays_as_the_tenant_deleted_it(self) -> None:
        """Deleting it once more, on its page or in the list, changes nothing: a new review is accepted."""
        ReviewService().delete_review(self.review)
        deleted = Review.all_objects.filter(pk=self.review.pk).values("deleted_at", "deleted_by_moderator")
        before = deleted.get()
        self.client.post(reverse("admin:reviews_review_delete", args=[self.review.pk]), {"post": "yes"})
        self.assertEqual(deleted.get(), before)
        self.moderate("delete_selected")
        self.assertEqual(deleted.get(), before)
        self.assertEqual(self.write_again(), (201, None))


class ReviewGuardedFieldsAdminTests(AdminTestCase):
    """A saved review keeps its rating and comment in the admin: the tenant changes them once, by the rules."""

    def test_rating_and_comment_are_read_only_on_change(self) -> None:
        """The change form shows the rating and the comment without inputs; a posted rating changes nothing."""
        review = Review.objects.create(booking=self.completed_booking(), rating=5, comment="Fine")
        url = reverse("admin:reviews_review_change", args=[review.pk])
        page = self.client.get(url)
        for field in ("rating", "comment"):
            with self.subTest(field=field):
                self.assertContains(page, f"field-{field}")
                self.assertNotContains(page, f'name="{field}"')
        self.client.post(url, {"booking": review.booking_id, "rating": 1, "comment": "Bad"})
        review.refresh_from_db()
        self.assertEqual((review.rating, review.comment), (5, "Fine"))

    def test_moderating_staff_deletes_a_review(self) -> None:
        """A staff member of the moderator group, without own rights, deletes a review softly, past the tenant rules."""
        review = Review.objects.create(booking=self.completed_booking(), rating=1, comment="Spam")
        self.client.force_login(create_user("moderator@example.com", MODERATOR_GROUP, is_staff=True))
        response = self.client.post(reverse("admin:reviews_review_delete", args=[review.pk]), {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Review.all_objects.get(pk=review.pk).is_deleted)
