"""Tests of the bookings admin: view only, sum column, list queries."""

from typing import Any

from django.contrib.auth import get_user_model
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


class BookingViewOnlyAdminTests(BookingAdminTestCase):
    """A booking is viewed in the admin, never added or changed there: the status changes through the API only."""

    def test_add_form_is_closed(self) -> None:
        """The add form of a booking is closed even for a superuser."""
        self.assertEqual(self.client.get(reverse("admin:bookings_booking_add")).status_code, 403)

    def test_change_form_shows_booking_but_refuses_changes(self) -> None:
        """The booking page opens without inputs; posting a new status is refused and the status stays."""
        booking = self.booking()
        url = reverse("admin:bookings_booking_change", args=[booking.pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'name="status"')
        data = {"listing": booking.listing_id, "tenant": booking.tenant_id, "start_date": booking.start_date,
                "end_date": booking.end_date, "guests": booking.guests,
                "price_per_night": booking.price_per_night, "status": BookingStatus.CANCELLED}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        version = booking.history.first().history_id
        revert_url = reverse("admin:bookings_booking_simple_history", args=[booking.pk, version])
        self.assertEqual(self.client.post(revert_url, data).status_code, 403)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.PENDING)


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
