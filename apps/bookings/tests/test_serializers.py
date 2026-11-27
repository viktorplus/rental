from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.bookings.constants import MAX_NIGHTS
from apps.bookings.serializers import BookingCreateSerializer, BookingSerializer
from apps.common.tests.factories import create_booking, create_listing, create_user


class BookingCreateSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.listing = create_listing(max_guests=2)

    def payload(self, start_in=10, nights=3, **fields):
        start = timezone.localdate() + timedelta(days=start_in)
        return {"listing": str(self.listing.id), "start_date": start, "end_date": start + timedelta(days=nights),
                **fields}

    def errors(self, **kwargs):
        serializer = BookingCreateSerializer(data=self.payload(**kwargs))
        self.assertFalse(serializer.is_valid())
        return serializer.errors

    def test_valid_without_guests(self):
        serializer = BookingCreateSerializer(data=self.payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_end_not_after_start(self):
        self.assertEqual(list(self.errors(nights=0)), ["end_date"])
        self.assertEqual(list(self.errors(nights=-2)), ["end_date"])

    def test_too_many_nights(self):
        self.assertEqual(list(self.errors(nights=MAX_NIGHTS + 1)), ["end_date"])

    def test_start_in_the_past(self):
        self.assertEqual(list(self.errors(start_in=-1)), ["start_date"])

    def test_guests_range(self):
        for guests in (0, 21):
            with self.subTest(guests=guests):
                self.assertEqual(list(self.errors(guests=guests)), ["guests"])

    def test_guests_not_limited_by_listing(self):
        # предел объявления проверит сервис броней: здесь только 1–20
        serializer = BookingCreateSerializer(data=self.payload(guests=20))
        self.assertTrue(serializer.is_valid(), serializer.errors)


class BookingSerializerTests(TestCase):
    def test_read_shape(self):
        booking = create_booking(create_listing(title="Altbau"), create_user("tenant@example.com"), guests=2)
        data = BookingSerializer(booking).data
        self.assertEqual(data["guests"], 2)
        self.assertIsNone(data["cancelled_at"])
        self.assertEqual(data["listing_title"], "Altbau")

    def test_all_fields_read_only(self):
        fields = BookingSerializer().fields
        self.assertEqual([name for name, field in fields.items() if not field.read_only], [])
