"""Tests of the booking serializers, without HTTP."""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.test import TestCase
from django.utils import timezone

from apps.bookings.constants import MAX_NIGHTS
from apps.bookings.models import Booking
from apps.bookings.serializers import BookingCreateSerializer, BookingSerializer
from apps.common.tests.factories import create_booking, create_listing, create_user
from apps.users.constants import TENANT_GROUP


class BookingCreateSerializerTests(TestCase):
    """Input of a new booking: the listing, the dates and the number of guests."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a listing that accepts two guests."""
        cls.listing = create_listing(max_guests=2)

    def payload(self, start_in: int = 10, nights: int = 3, **fields: Any) -> dict[str, Any]:
        """Collect the booking input: check-in start_in days from today for the given number of nights."""
        start = timezone.localdate() + timedelta(days=start_in)
        return {"listing": str(self.listing.id), "start_date": start, "end_date": start + timedelta(days=nights),
                **fields}

    def errors(self, **kwargs: Any) -> dict[str, Any]:
        """Return the serializer errors for input that is known to be wrong."""
        serializer = BookingCreateSerializer(data=self.payload(**kwargs))
        self.assertFalse(serializer.is_valid())
        return serializer.errors

    def test_valid_without_guests(self) -> None:
        """The number of guests may be left out; the listing comes back as its UUID."""
        serializer = BookingCreateSerializer(data=self.payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["listing"], self.listing.id)

    def test_listing_is_checked_as_uuid_only(self) -> None:
        """A listing that is not a UUID is a field error; an unknown, deleted or hidden one passes alike."""
        # Whether a UUID names a listing that can be booked, the service decides.
        self.assertEqual(list(self.errors(listing="42")), ["listing"])
        deleted = create_listing(owner=self.listing.owner)
        deleted.delete()
        hidden = create_listing(owner=self.listing.owner, is_active=False)
        for listing_id in (uuid.uuid4(), deleted.id, hidden.id):
            with self.subTest(listing=listing_id):
                serializer = BookingCreateSerializer(data=self.payload(listing=str(listing_id)))
                self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_end_not_after_start(self) -> None:
        """Check-out on the check-in day or earlier: the model rule's error on the end_date field."""
        for nights in (0, -2):
            with self.subTest(nights=nights):
                self.assertEqual(self.errors(nights=nights), {"end_date": ["Check-out must be after check-in"]})

    def test_too_many_nights(self) -> None:
        """A booking longer than the limit: an error on the end_date field with the number of nights in the text."""
        errors = self.errors(nights=MAX_NIGHTS + 1)
        self.assertEqual(errors, {"end_date": ["Booking cannot be longer than 30 nights"]})

    def test_start_in_the_past(self) -> None:
        """Check-in in the past: an error on the start_date field, a model rule."""
        self.assertEqual(list(self.errors(start_in=-1)), ["start_date"])

    def test_guests_range(self) -> None:
        """Fewer than MIN_GUESTS or more than MAX_GUESTS guests: an error on the guests field."""
        for guests in (0, 21):
            with self.subTest(guests=guests):
                self.assertEqual(list(self.errors(guests=guests)), ["guests"])

    def test_listing_guest_limit_is_not_read(self) -> None:
        """The input check does not read the listing, so a hidden listing tells nothing about its guest limit."""
        # The service checks the limit after it knows the listing is public.
        hidden = create_listing(owner=self.listing.owner, is_active=False, max_guests=2)
        serializer = BookingCreateSerializer(data=self.payload(listing=str(hidden.id), guests=3))
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_validated_data_builds_booking_that_passes_full_clean(self) -> None:
        """A booking built from the validated data, a tenant and the night price passes full_clean() and saves."""
        serializer = BookingCreateSerializer(data=self.payload(guests=2))
        self.assertTrue(serializer.is_valid(), serializer.errors)
        tenant = create_user("tenant@example.com", TENANT_GROUP)
        data = {**serializer.validated_data, "listing": self.listing}
        booking = Booking(**data, tenant=tenant, price_per_night=self.listing.price)
        booking.full_clean()
        booking.save()
        self.assertEqual(booking.total_price, self.listing.price * 3)


class BookingSerializerTests(TestCase):
    """A booking in an API response."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a tenant and a listing at 80.50 per night."""
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)
        cls.listing = create_listing(title="Altbau", price=Decimal("80.50"))

    def test_read_shape(self) -> None:
        """The response has guests, the listing title, the night price, nights, the sum and empty cancellation."""
        booking = create_booking(self.listing, self.tenant, nights=3, guests=2)
        data = BookingSerializer(booking).data
        self.assertEqual((data["guests"], data["listing_title"]), (2, "Altbau"))
        self.assertEqual((data["price_per_night"], data["nights"], data["total_price"]), ("80.50", 3, "241.50"))
        self.assertEqual((data["cancelled_at"], data["cancellation_reason"]), (None, ""))

    def test_cancelled_booking_shows_reason(self) -> None:
        """A cancelled booking shows the cancellation time and reason."""
        booking = create_booking(self.listing, self.tenant, status="cancelled", cancellation_reason="Water damage")
        data = BookingSerializer(booking).data
        self.assertEqual(data["cancellation_reason"], "Water damage")
        self.assertIsNotNone(data["cancelled_at"])

    def test_tenant_name_only_once_confirmed(self) -> None:
        """The tenant's first and last name appear for a confirmed and a completed booking, null before and after."""
        expected = {"pending": None, "rejected": None, "cancelled": None, "expired": None,
                    "confirmed": "Test User", "completed": "Test User"}
        for status, name in expected.items():
            with self.subTest(status=status):
                booking = create_booking(self.listing, self.tenant, start_in=-5 if status == "completed" else 10,
                                         status=status)
                data = BookingSerializer(booking).data
                self.assertEqual(data["tenant_name"], name)
                self.assertNotIn("tenant", data)

    def test_all_fields_read_only(self) -> None:
        """A booking in a response has no writable field."""
        fields = BookingSerializer().fields
        self.assertEqual([name for name, field in fields.items() if not field.read_only], [])
        for name in ("price_per_night", "nights", "total_price", "cancelled_at", "cancellation_reason"):
            self.assertIn(name, fields)
