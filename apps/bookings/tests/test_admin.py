from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.bookings.choices import BookingStatus
from apps.common.tests.factories import create_booking, create_listing, create_user


class CancelInAdminTests(TestCase):

    def test_cancelling_in_admin_sets_cancelled_at(self):
        admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin")
        booking = create_booking(create_listing(), create_user("tenant@example.com"))
        self.client.force_login(admin)
        url = reverse("admin:bookings_booking_change", args=[booking.pk])
        response = self.client.post(url, {
            "listing": booking.listing_id, "tenant": booking.tenant_id,
            "start_date": booking.start_date, "end_date": booking.end_date,
            "status": BookingStatus.CANCELLED, "total_price": booking.total_price, "guests": booking.guests,
        })
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.CANCELLED)
        self.assertIsNotNone(booking.cancelled_at)
