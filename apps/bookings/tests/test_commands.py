"""Tests of the complete_bookings command."""

from datetime import timedelta
from io import StringIO
from typing import Any
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.constants import REQUEST_ANSWER_HOURS
from apps.bookings.models import Booking
from apps.bookings.repositories import BookingRepository
from apps.bookings.services import BookingService
from apps.common.tests.factories import create_booking, create_landlord, create_listing, create_tenant
from apps.users.models import OutboxMail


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

    def test_request_without_an_answer_in_time_expires_and_the_tenant_gets_a_mail(self) -> None:
        """A request REQUEST_ANSWER_HOURS old expires, a younger one stays; the tenant of the first gets a mail."""
        listing, tenant = create_listing(owner=create_landlord()), create_tenant()
        late, fresh = create_booking(listing, tenant, 30), create_booking(listing, tenant, 40)
        Booking.objects.filter(pk=late.pk).update(created_at=timezone.now() - timedelta(hours=REQUEST_ANSWER_HOURS))
        self.assertEqual(self.run_command(), "Completed: 0. Expired: 1.")
        self.assertEqual([Booking.objects.get(pk=booking.pk).status for booking in (late, fresh)],
                         [BookingStatus.EXPIRED, BookingStatus.PENDING])
        self.assertEqual(list(OutboxMail.objects.values_list("to", "subject")),
                         [(tenant.email, f"Booking request expired without an answer: {listing.title}")])


class CompleteBookingsOneByOneTests(TestCase):
    """Each booking moves in its own transaction: one failure or one changed booking does not stop the others."""

    @classmethod
    def setUpTestData(cls) -> None:
        """A listing and a tenant."""
        cls.listing, cls.tenant = create_listing(owner=create_landlord()), create_tenant()

    def test_invalid_booking_is_logged_and_the_others_move(self) -> None:
        """full_clean() refuses one finished stay: it keeps its status, the other stay and request still move."""
        broken = create_booking(self.listing, self.tenant, -5, 4, status=BookingStatus.CONFIRMED)
        ended = create_booking(self.listing, self.tenant, -9, 2, status=BookingStatus.CONFIRMED)
        stale = create_booking(self.listing, self.tenant, -1, 2)
        real_full_clean = Booking.full_clean

        def full_clean(booking: Booking, *args: Any, **kwargs: Any) -> None:
            """Refuse the broken booking as invalid data would; check the others for real."""
            if booking.pk == broken.pk:
                raise ValidationError({"guests": "Broken data"})
            real_full_clean(booking, *args, **kwargs)

        with (mock.patch.object(Booking, "full_clean", autospec=True, side_effect=full_clean),
              self.assertLogs("apps.bookings.services.bookings", "WARNING") as logs):
            self.assertEqual(BookingService().complete_bookings(), (1, 1))
        self.assertIn(str(broken.pk), "\n".join(logs.output))
        for booking, status in ((broken, BookingStatus.CONFIRMED), (ended, BookingStatus.COMPLETED),
                                (stale, BookingStatus.EXPIRED)):
            with self.subTest(status=status):
                booking.refresh_from_db()
                self.assertEqual(booking.status, status)

    def test_booking_changed_after_the_query_is_skipped(self) -> None:
        """A stay cancelled between the query and its move keeps the cancellation and is not counted."""
        cancelled = create_booking(self.listing, self.tenant, -5, 4, status=BookingStatus.CONFIRMED)
        ended = create_booking(self.listing, self.tenant, -9, 2, status=BookingStatus.CONFIRMED)
        found = list(BookingRepository().ended_confirmed(timezone.localdate()))
        # The objects the query returned stay CONFIRMED in memory; in the database one is cancelled meanwhile.
        Booking.objects.filter(pk=cancelled.pk).update(status=BookingStatus.CANCELLED,
                                                      cancelled_at=timezone.now())
        with mock.patch.object(BookingRepository, "ended_confirmed", return_value=found):
            self.assertEqual(BookingService().complete_bookings(), (1, 0))
        cancelled.refresh_from_db()
        ended.refresh_from_db()
        self.assertEqual((cancelled.status, ended.status), (BookingStatus.CANCELLED, BookingStatus.COMPLETED))
