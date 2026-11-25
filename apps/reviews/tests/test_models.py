from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.bookings.choices import BookingStatus
from apps.common.tests.factories import create_booking, create_listing, create_user
from apps.reviews.constants import REVIEW_WINDOW_DAYS
from apps.reviews.models import Review


class ReviewConstraintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        listing = create_listing()
        cls.tenant = create_user("tenant@example.com")
        cls.booking = create_booking(listing, cls.tenant, start_in=-10, nights=3, status="completed")

    def test_one_review_per_booking(self):
        Review.objects.create(booking=self.booking, rating=5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Review.objects.create(booking=self.booking, rating=4)

    def test_rating_from_1_to_5(self):
        for rating in (0, 6):
            with self.subTest(rating=rating), self.assertRaises(IntegrityError), transaction.atomic():
                Review.objects.create(booking=self.booking, rating=rating)
        Review.objects.create(booking=self.booking, rating=1)
        Review.objects.update(rating=5)

    def test_author_and_listing_come_from_booking(self):
        review = Review.objects.create(booking=self.booking, rating=5)
        self.assertEqual((review.booking.tenant, review.booking.listing), (self.tenant, self.booking.listing))

    def test_booking_with_review_cannot_be_deleted(self):
        Review.objects.create(booking=self.booking, rating=5)
        with self.assertRaises(ProtectedError):
            self.booking.delete()


class ReviewCleanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.listing = create_listing()
        cls.tenant = create_user("tenant@example.com")

    def review(self, status=BookingStatus.COMPLETED, ended_days_ago=1):
        nights = 3
        booking = create_booking(self.listing, self.tenant, start_in=-ended_days_ago - nights, nights=nights,
                                 status=status)
        return Review(booking=booking, rating=5)

    def assert_booking_error(self, review):
        with self.assertRaises(ValidationError) as ctx:
            review.full_clean()
        self.assertIn("booking", ctx.exception.message_dict)

    def test_confirmed_and_completed_bookings_can_be_reviewed_after_check_out(self):
        for status in (BookingStatus.CONFIRMED, BookingStatus.COMPLETED):
            with self.subTest(status=status):
                self.review(status=status).full_clean()

    def test_other_statuses_cannot_be_reviewed(self):
        for status in (BookingStatus.PENDING, BookingStatus.REJECTED, BookingStatus.CANCELLED,
                       BookingStatus.EXPIRED):
            with self.subTest(status=status):
                self.assert_booking_error(self.review(status=status))

    def test_stay_must_be_over(self):
        self.review(ended_days_ago=0).full_clean()
        self.assert_booking_error(self.review(status=BookingStatus.CONFIRMED, ended_days_ago=-1))

    def test_review_window_after_check_out(self):
        self.review(ended_days_ago=REVIEW_WINDOW_DAYS).full_clean()
        self.assert_booking_error(self.review(ended_days_ago=REVIEW_WINDOW_DAYS + 1))

    def test_existing_review_can_be_edited_after_window(self):
        review = self.review(ended_days_ago=REVIEW_WINDOW_DAYS + 30)
        review.save()
        review.rating = 4
        review.full_clean()
