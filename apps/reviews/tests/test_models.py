"""Tests of the review model: database constraints, clean() of a new review, edit and delete by the data."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.common.tests.factories import create_booking, create_listing, create_user
from apps.reviews.constants import COMMENT_MAX_LENGTH, REVIEW_WINDOW_DAYS
from apps.reviews.models import Review
from apps.users.constants import TENANT_GROUP


class ReviewTestCase(TestCase):
    """Common base: a completed booking of a tenant for the whole class."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a booking that ended three days ago and is completed."""
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)
        cls.booking = create_booking(create_listing(), cls.tenant, start_in=-6, nights=3,
                                     status=BookingStatus.COMPLETED)

    def raw_update_rejected(self, sql: str, params: list[object]) -> None:
        """Check that the database refuses this raw UPDATE of the reviews table."""
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)


class ReviewConstraintTests(ReviewTestCase):
    """Constraints of a review: one live review per booking, rating 1 to 5, comment limit, protected booking."""

    def test_second_live_review_fails_full_clean(self) -> None:
        """A second live review of the same booking fails the full check."""
        Review.objects.create(booking=self.booking, rating=5)
        with self.assertRaises(ValidationError) as ctx:
            Review(booking=self.booking, rating=4).full_clean()
        self.assertIn("This booking already has a review", ctx.exception.messages)

    def test_second_live_review_rejected_by_db(self) -> None:
        """The database refuses two live reviews of one booking, even when raw SQL brings a deleted one back."""
        first = Review.objects.create(booking=self.booking, rating=5)
        first.delete()
        Review.objects.create(booking=self.booking, rating=4)
        self.raw_update_rejected("UPDATE reviews SET deleted_at = NULL", [])

    def test_deleted_review_does_not_block_new_one(self) -> None:
        """After a review is deleted, a new review of the same booking passes the full check and is saved."""
        Review.objects.create(booking=self.booking, rating=5).delete()
        review = Review(booking=self.booking, rating=3)
        review.full_clean()
        review.save()
        self.assertEqual(Review.all_objects.filter(booking=self.booking).count(), 2)

    def test_rating_from_1_to_5(self) -> None:
        """Rating from 1 to 5: the bounds pass, values beyond them do not."""
        for rating in (0, 6):
            with self.subTest(rating=rating), self.assertRaises(IntegrityError), transaction.atomic():
                Review.objects.create(booking=self.booking, rating=rating)
        Review.objects.create(booking=self.booking, rating=1)
        Review.objects.update(rating=5)

    def test_comment_over_limit_fails_full_clean(self) -> None:
        """A comment of COMMENT_MAX_LENGTH characters passes, one more is an error on comment."""
        review = Review(booking=self.booking, rating=5, comment="x" * COMMENT_MAX_LENGTH)
        review.full_clean()
        review.comment += "x"
        with self.assertRaises(ValidationError) as ctx:
            review.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"comment"})

    def test_comment_over_limit_rejected_by_db(self) -> None:
        """The database refuses a comment over the limit even when it is written with raw SQL."""
        Review.objects.create(booking=self.booking, rating=5)
        self.raw_update_rejected("UPDATE reviews SET comment = %s", ["x" * (COMMENT_MAX_LENGTH + 1)])

    def test_comment_limit_counts_characters_not_bytes(self) -> None:
        """Cyrillic letters up to the limit pass the model and the CHECK; one more is refused by both."""
        review = Review(booking=self.booking, rating=5, comment="ж" * COMMENT_MAX_LENGTH)
        review.full_clean()
        review.save()
        review.refresh_from_db()
        self.assertEqual(review.comment, "ж" * COMMENT_MAX_LENGTH)
        review.comment += "ж"
        with self.assertRaises(ValidationError) as ctx:
            review.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"comment"})
        self.raw_update_rejected("UPDATE reviews SET comment = %s", ["ж" * (COMMENT_MAX_LENGTH + 1)])

    def test_author_and_listing_come_from_booking(self) -> None:
        """The author and the listing of a review come from the booking: the review has no fields of its own."""
        review = Review.objects.create(booking=self.booking, rating=5)
        self.assertEqual((review.booking.tenant, review.booking.listing), (self.tenant, self.booking.listing))
        self.assertEqual(list(self.booking.reviews.all()), [review])

    def test_booking_with_review_cannot_be_deleted(self) -> None:
        """A booking that has a review, even a deleted one, cannot be deleted."""
        Review.objects.create(booking=self.booking, rating=5).delete()
        with self.assertRaises(ProtectedError):
            self.booking.delete()


class ReviewCleanTests(TestCase):
    """Checks of a new review in clean(): booking status, end of the stay, review window."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a listing and a tenant."""
        cls.listing = create_listing()
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)

    def review(self, status: str = BookingStatus.COMPLETED, ended_days_ago: int = 1) -> Review:
        """Build an unsaved review of a booking in this status that ended this many days ago."""
        nights = 3
        booking = create_booking(self.listing, self.tenant, start_in=-ended_days_ago - nights, nights=nights,
                                 status=status)
        return Review(booking=booking, rating=5)

    def assert_booking_error(self, review: Review) -> None:
        """Check that the full check of the review names the booking field."""
        with self.assertRaises(ValidationError) as ctx:
            review.full_clean()
        self.assertIn("booking", ctx.exception.message_dict)

    def test_confirmed_and_completed_bookings_can_be_reviewed_after_check_out(self) -> None:
        """A review can be left about a confirmed or completed booking after check-out."""
        for status in (BookingStatus.CONFIRMED, BookingStatus.COMPLETED):
            with self.subTest(status=status):
                self.review(status=status).full_clean()

    def test_other_statuses_cannot_be_reviewed(self) -> None:
        """A booking in other statuses cannot be reviewed."""
        for status in (BookingStatus.PENDING, BookingStatus.REJECTED, BookingStatus.CANCELLED,
                       BookingStatus.EXPIRED):
            with self.subTest(status=status):
                self.assert_booking_error(self.review(status=status))

    def test_stay_must_be_over(self) -> None:
        """A review is possible on the check-out day, but not earlier."""
        self.review(ended_days_ago=0).full_clean()
        self.assert_booking_error(self.review(status=BookingStatus.CONFIRMED, ended_days_ago=-1))

    def test_review_window_after_check_out(self) -> None:
        """A review is possible within REVIEW_WINDOW_DAYS after check-out, then the window is closed."""
        self.review(ended_days_ago=REVIEW_WINDOW_DAYS).full_clean()
        self.assert_booking_error(self.review(ended_days_ago=REVIEW_WINDOW_DAYS + 1))

    def test_existing_review_passes_after_window(self) -> None:
        """A saved review passes the full check after the window is closed: clean() checks new reviews only."""
        review = self.review(ended_days_ago=REVIEW_WINDOW_DAYS + 30)
        review.save()
        review.rating = 4
        review.full_clean()


class ReviewEditDeleteTests(ReviewTestCase):
    """can_edit() and can_delete() answer from the data: one edit and one deletion per booking."""

    def edit(self, review: Review) -> None:
        """Edit the review the way the service will do it: new rating and the edit time."""
        review.rating = 4
        review.edited_at = timezone.now()
        review.save()

    def test_live_review_can_be_edited_and_deleted(self) -> None:
        """A new live review can be edited and deleted."""
        review = Review.objects.create(booking=self.booking, rating=5)
        self.assertEqual((review.can_edit(), review.can_delete()), (True, True))

    def test_edited_review_can_be_deleted_but_not_edited_again(self) -> None:
        """After one edit the review cannot be edited again, but can still be deleted."""
        review = Review.objects.create(booking=self.booking, rating=5)
        self.edit(review)
        self.assertEqual((review.can_edit(), review.can_delete()), (False, True))

    def test_deleted_review_can_be_neither_edited_nor_deleted(self) -> None:
        """A deleted review can be neither edited nor deleted again."""
        review = Review.objects.create(booking=self.booking, rating=5)
        review.delete()
        self.assertEqual((review.can_edit(), review.can_delete()), (False, False))

    def test_review_after_deletion_can_be_neither_edited_nor_deleted(self) -> None:
        """After a deletion a new review of the booking is created, but it can be neither edited nor deleted."""
        Review.objects.create(booking=self.booking, rating=5).delete()
        new = Review(booking=self.booking, rating=2)
        new.full_clean()
        new.save()
        self.assertEqual((new.can_edit(), new.can_delete()), (False, False))

    def test_edit_then_delete_then_new_review(self) -> None:
        """Edit, then delete, then a new review: the new one is frozen, the old one stays in the table."""
        review = Review.objects.create(booking=self.booking, rating=5)
        self.edit(review)
        review.delete()
        new = Review.objects.create(booking=self.booking, rating=3)
        self.assertEqual((new.can_edit(), new.can_delete()), (False, False))
        self.assertEqual(list(self.booking.reviews.all()), [new])

    def test_str_makes_no_queries(self) -> None:
        """str() of a loaded review makes no queries: it shows the booking id, not the booking."""
        Review.objects.create(booking=self.booking, rating=5)
        review = Review.objects.get()
        with self.assertNumQueries(0):
            str(review)
