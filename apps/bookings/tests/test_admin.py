"""Tests of the bookings admin: status changes on the form, sum column, list queries."""

from typing import Any

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.common.tests.admin_helpers import changelist_query_count
from apps.common.tests.factories import create_booking, create_listing, create_user
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP


class BookingAdminTestCase(TestCase):
    """Common base: a superuser logged in, an owner and a tenant."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a superuser, an owner and a tenant."""
        cls.admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin",
                                                              last_name="User")
        cls.owner = create_user("owner@example.com", LANDLORD_GROUP)
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)

    def setUp(self) -> None:
        """Log in to the admin as the superuser."""
        self.client.force_login(self.admin)

    def booking(self, **fields: Any) -> Booking:
        """Create a booking of the tenant on a new listing of the owner."""
        return create_booking(create_listing(owner=self.owner), self.tenant, **fields)


class StatusChangeInAdminTests(BookingAdminTestCase):
    """The status changes through the change form, and only along the transition table."""

    def post_status(self, booking: Booking, status: str, reason: str = "") -> HttpResponse:
        """Send the change form of the booking with a new status and reason, the other fields unchanged."""
        return self.client.post(reverse("admin:bookings_booking_change", args=[booking.pk]), {
            "listing": booking.listing_id, "tenant": booking.tenant_id,
            "start_date": booking.start_date, "end_date": booking.end_date, "guests": booking.guests,
            "price_per_night": booking.price_per_night, "status": status, "cancellation_reason": reason,
        })

    def test_cancelling_in_admin_sets_time_and_keeps_reason(self) -> None:
        """Changing the status to cancelled on the form sets the cancellation time and stores the reason."""
        booking = self.booking()
        response = self.post_status(booking, BookingStatus.CANCELLED, reason="Owner request")
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual((booking.status, booking.cancellation_reason), (BookingStatus.CANCELLED, "Owner request"))
        self.assertIsNotNone(booking.cancelled_at)

    def test_forbidden_transition_is_shown_on_form(self) -> None:
        """A change out of a final status is refused: the form shows the error and the status stays."""
        booking = self.booking(start_in=-10, status=BookingStatus.COMPLETED)
        response = self.post_status(booking, BookingStatus.PENDING)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["adminform"].form.errors), ["status"])
        self.assertContains(response, "Cannot change status from completed to pending")
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.COMPLETED)


class BookingChangelistTests(BookingAdminTestCase):
    """The booking list: night price and sum columns, no query for every row."""

    def test_list_shows_night_price_and_sum(self) -> None:
        """The list has the night price column and the sum column counted by the model: 3 nights at 80 are 240."""
        self.booking(nights=3)
        response = self.client.get(reverse("admin:bookings_booking_changelist"))
        self.assertContains(response, "column-price_per_night")
        self.assertContains(response, '<td class="field-total_price">240.00</td>', html=False)

    def test_query_count_does_not_grow_with_rows(self) -> None:
        """The number of list queries does not grow with the number of bookings (list_select_related)."""
        for _ in range(2):
            self.booking()
        few = changelist_query_count(self.client, "bookings_booking")
        for _ in range(4):
            self.booking()
        many = changelist_query_count(self.client, "bookings_booking")
        self.assertEqual(few, many)

    def test_booking_cannot_be_deleted(self) -> None:
        """The delete page of a booking is closed even for a superuser: a booking is cancelled, not erased."""
        booking = self.booking()
        self.assertEqual(self.client.get(reverse("admin:bookings_booking_delete", args=[booking.pk])).status_code,
                         403)
