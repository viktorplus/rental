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
        # save() сам выравнивает cancelled_at, поэтому CHECK проверяем через bulk_create: он save() не вызывает
        for status, cancelled_at in [(BookingStatus.CANCELLED, None), (BookingStatus.PENDING, timezone.now())]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                Booking.objects.bulk_create([self.booking(status=status, cancelled_at=cancelled_at)])
        self.booking(status=BookingStatus.CANCELLED, cancelled_at=timezone.now()).save()

    def test_guests_between_1_and_20(self):
        self.assert_rejected_by_db(guests=0)
        self.assert_rejected_by_db(guests=21)
        self.booking(guests=1).save()
        self.booking(guests=20).save()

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

    def test_more_guests_than_listing_accepts_reported_on_guests(self):
        self.booking(guests=self.listing.max_guests).full_clean()
        with self.assertRaises(ValidationError) as ctx:
            self.booking(guests=self.listing.max_guests + 1).full_clean()
        self.assertIn("guests", ctx.exception.message_dict)


class BookingCancelTests(BookingTestCase):

    def cancel(self, booking):
        booking.status = BookingStatus.CANCELLED
        booking.save(update_fields=["status", "cancelled_at", "updated_at"])

    def test_cancel_by_save_sets_cancelled_at_without_full_clean(self):
        booking = create_booking(self.listing, self.tenant)
        self.cancel(booking)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.CANCELLED)
        self.assertIsNotNone(booking.cancelled_at)

    def test_saving_again_keeps_cancelled_at(self):
        booking = create_booking(self.listing, self.tenant)
        self.cancel(booking)
        cancelled_at = booking.cancelled_at
        booking.save()
        booking.refresh_from_db()
        self.assertEqual(booking.cancelled_at, cancelled_at)

    def test_leaving_cancelled_clears_cancelled_at(self):
        booking = create_booking(self.listing, self.tenant)
        self.cancel(booking)
        booking.status = BookingStatus.PENDING
        booking.save()
        booking.refresh_from_db()
        self.assertIsNone(booking.cancelled_at)
