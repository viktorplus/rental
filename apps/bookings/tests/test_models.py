from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.constants import MAX_DAYS_AHEAD, MAX_NIGHTS
from apps.bookings.models import Booking
from apps.common.tests.factories import booking_data, create_booking, create_listing, create_user


class BookingTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.listing = create_listing()
        cls.tenant = create_user("tenant@example.com")

    def booking(self, **kwargs):
        return Booking(**booking_data(self.listing, self.tenant, **kwargs))


class BookingConstraintTests(BookingTestCase):

    def assert_rejected_by_db(self, **kwargs):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.booking(**kwargs).save()

    def test_end_date_must_be_after_start_date(self):
        self.assert_rejected_by_db(nights=0)
        self.assert_rejected_by_db(nights=-2)

    def test_at_most_max_nights(self):
        self.assert_rejected_by_db(nights=MAX_NIGHTS + 1)
        self.booking(nights=MAX_NIGHTS).save()

    def test_unknown_status_rejected(self):
        self.assert_rejected_by_db(status="paid")

    def test_expired_status_is_saved(self):
        booking = self.booking(start_in=-2)
        booking.status = BookingStatus.EXPIRED
        booking.save()
        booking.refresh_from_db()
        self.assertEqual(booking.status, "expired")

    def test_total_price_must_be_positive(self):
        self.assert_rejected_by_db(total_price=0)

    def test_cancelled_at_matches_status(self):
        self.assert_rejected_by_db(status=BookingStatus.CANCELLED, cancelled_at=None)
        self.assert_rejected_by_db(status=BookingStatus.PENDING, cancelled_at=timezone.now())
        self.booking(status=BookingStatus.CANCELLED, cancelled_at=timezone.now()).save()

    def test_factory_sets_cancelled_at_for_cancelled_booking(self):
        booking = create_booking(self.listing, self.tenant, status=BookingStatus.CANCELLED)
        self.assertIsNotNone(booking.cancelled_at)

    def test_listing_with_bookings_cannot_be_hard_deleted(self):
        create_booking(self.listing, self.tenant)
        with self.assertRaises(ProtectedError):
            self.listing.hard_delete()


class BookingCleanTests(BookingTestCase):

    def assert_start_date_error(self, **kwargs):
        with self.assertRaises(ValidationError) as ctx:
            self.booking(**kwargs).full_clean()
        self.assertIn("start_date", ctx.exception.message_dict)

    def test_new_booking_cannot_start_in_the_past(self):
        self.assert_start_date_error(start_in=-1)

    def test_new_booking_can_start_today(self):
        self.booking(start_in=0).full_clean()

    def test_new_booking_not_further_than_max_days_ahead(self):
        self.booking(start_in=MAX_DAYS_AHEAD).full_clean()
        self.assert_start_date_error(start_in=MAX_DAYS_AHEAD + 1)

    def test_max_nights_reported_by_full_clean(self):
        with self.assertRaises(ValidationError):
            self.booking(nights=MAX_NIGHTS + 1).full_clean()

    def test_existing_past_booking_passes_full_clean(self):
        booking = create_booking(self.listing, self.tenant, start_in=-20, nights=5)
        booking.status = "completed"
        booking.full_clean()

    def test_full_clean_sets_and_clears_cancelled_at(self):
        booking = create_booking(self.listing, self.tenant)
        booking.status = BookingStatus.CANCELLED
        booking.full_clean()
        booking.save()
        self.assertIsNotNone(booking.cancelled_at)
        booking.status = BookingStatus.PENDING
        booking.full_clean()
        self.assertIsNone(booking.cancelled_at)
