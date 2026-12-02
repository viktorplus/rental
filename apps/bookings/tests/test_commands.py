"""Tests of the complete_bookings command."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.bookings.choices import BookingStatus
from apps.common.tests.factories import create_booking, create_landlord, create_listing, create_tenant


class CompleteBookingsCommandTests(TestCase):
    """Finished stays become completed, unanswered requests after their check-in day expired; nothing else moves."""

    def run_command(self) -> str:
        """Run the command and return what it printed."""
        out = StringIO()
        call_command("complete_bookings", stdout=out)
        return out.getvalue().strip()

    def test_before_and_after_and_again(self) -> None:
        """Each booking before and after the run; a second run moves nothing."""
        listing, tenant = create_listing(owner=create_landlord()), create_tenant()
        table = [
            # check-in in days, nights, status before, status after
            (-5, 4, BookingStatus.CONFIRMED, BookingStatus.COMPLETED),  # left yesterday
            (-3, 3, BookingStatus.CONFIRMED, BookingStatus.COMPLETED),  # leaves today
            (-1, 3, BookingStatus.CONFIRMED, BookingStatus.CONFIRMED),  # stays until the day after tomorrow
            (-1, 2, BookingStatus.PENDING, BookingStatus.EXPIRED),  # check-in day was yesterday
            (0, 2, BookingStatus.PENDING, BookingStatus.PENDING),  # check-in today: the landlord may still answer
            (-9, 2, BookingStatus.CANCELLED, BookingStatus.CANCELLED),
            (-12, 2, BookingStatus.REJECTED, BookingStatus.REJECTED),
        ]
        bookings = [(create_booking(listing, tenant, start_in, nights, status=before), after)
                    for start_in, nights, before, after in table]
        self.assertEqual(self.run_command(), "Completed: 2. Expired: 1.")
        for booking, after in bookings:
            with self.subTest(start=booking.start_date, status=booking.status):
                booking.refresh_from_db()
                self.assertEqual(booking.status, after)
        self.assertEqual(self.run_command(), "Completed: 0. Expired: 0.")
