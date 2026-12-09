"""Tests of the booking layers without HTTP, and the races of two bookings at the same moment (MySQL only)."""

import threading
import time
import uuid
from datetime import date, timedelta
from unittest import mock, skipUnless

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.constants import MAX_PENDING_BOOKINGS, REQUEST_ANSWER_HOURS
from apps.bookings.errors import BookingNotFoundError, DatesUnavailableError, PendingLimitError
from apps.bookings.models import Booking
from apps.bookings.repositories import BookingRepository
from apps.bookings.services import BookingService
from apps.common.tests.factories import booking_data, create_booking, create_landlord, create_listing, create_tenant
from apps.listings.errors import ListingNotFoundError
from apps.listings.models import Listing
from apps.listings.repositories import ListingRepository
from apps.users.tests.test_confirmation import wait_for_mails


class BookingRepositoryTests(TestCase):
    """What the repository counts and finds; the listing lock query."""

    @classmethod
    def setUpTestData(cls) -> None:
        """A public listing, a hidden one and a tenant."""
        cls.listing = create_listing(owner=create_landlord())
        cls.hidden = create_listing(owner=cls.listing.owner, is_active=False)
        cls.tenant = create_tenant()

    def test_count_pending_skips_stale_and_answered(self) -> None:
        """A future request counts; a stale one, a confirmed one and another tenant's do not."""
        create_booking(self.listing, self.tenant, start_in=5)
        create_booking(self.listing, self.tenant, start_in=0, nights=1)
        create_booking(self.listing, self.tenant, start_in=-1, nights=1)
        create_booking(self.listing, self.tenant, start_in=20, status=BookingStatus.CONFIRMED)
        create_booking(self.listing, create_tenant("other@example.com"), start_in=30)
        self.assertEqual(BookingRepository().count_pending(self.tenant, timezone.now()), 2)

    def test_request_past_its_answer_time_holds_neither_dates_nor_limit(self) -> None:
        """REQUEST_ANSWER_HOURS after it came a request frees its dates and the limit before the command expires it."""
        late = create_booking(self.listing, self.tenant, start_in=30)
        now = timezone.now()
        repository = BookingRepository()
        self.assertEqual((repository.count_pending(self.tenant, now),
                          repository.has_overlap(self.listing, late.start_date, late.end_date, now)), (1, True))
        Booking.objects.filter(pk=late.pk).update(created_at=now - timedelta(hours=REQUEST_ANSWER_HOURS))
        self.assertEqual((repository.count_pending(self.tenant, now),
                          repository.has_overlap(self.listing, late.start_date, late.end_date, now)), (0, False))

    def test_public_listing_for_update(self) -> None:
        """The lock query finds a public listing and nothing for a hidden or unknown one."""
        repository = ListingRepository()
        self.assertEqual(repository.get_public_for_update(self.listing.pk), self.listing)
        self.assertIsNone(repository.get_public_for_update(self.hidden.pk))
        self.assertIsNone(repository.get_public_for_update(uuid.uuid4()))

    def test_lists_with_equal_dates_end_with_pk(self) -> None:
        """Bookings with the same check-in and creation time come by pk: the pages of a list do not overlap."""
        second = create_listing(owner=self.listing.owner)
        late, early = uuid.UUID(int=2), uuid.UUID(int=1)
        create_booking(self.listing, self.tenant, id=late)
        create_booking(second, self.tenant, id=early)
        Booking.objects.filter(pk__in=(late, early)).update(created_at=timezone.now())
        repository = BookingRepository()
        for name, bookings in (("for_tenant", repository.for_tenant(self.tenant)),
                               ("incoming", repository.incoming(self.listing.owner, timezone.now()))):
            with self.subTest(name):
                self.assertEqual([booking.pk for booking in bookings], [early, late])


class BookingServiceTests(TestCase):
    """The service with substituted repositories: the order of the rules without a database."""

    def test_listing_comes_from_the_lock_query(self) -> None:
        """create_booking takes the listing with get_public_for_update; no public listing stops it at once."""
        listings = mock.Mock(spec=ListingRepository)
        listings.get_public_for_update.return_value = None
        bookings = mock.Mock(spec=BookingRepository)
        data = {"listing": uuid.uuid4(), "start_date": date(2027, 1, 10), "end_date": date(2027, 1, 12)}
        with self.assertRaises(ListingNotFoundError):
            BookingService(bookings, listings).create_booking(mock.Mock(pk=uuid.uuid4()), data)
        listings.get_public_for_update.assert_called_once_with(data["listing"])
        bookings.count_pending.assert_not_called()
        bookings.create.assert_not_called()

    def test_tenant_is_locked_before_the_listing(self) -> None:
        """create_booking locks the tenant row, then the listing row, and only then counts the waiting requests."""
        calls = mock.Mock()
        bookings, listings = mock.Mock(spec=BookingRepository), mock.Mock(spec=ListingRepository)
        calls.attach_mock(bookings.lock_tenant, "lock_tenant")
        calls.attach_mock(listings.get_public_for_update, "get_public_for_update")
        calls.attach_mock(bookings.count_pending, "count_pending")
        listings.get_public_for_update.return_value = Listing(owner_id=uuid.uuid4())
        bookings.count_pending.return_value = MAX_PENDING_BOOKINGS
        tenant = mock.Mock(pk=uuid.uuid4())
        data = {"listing": uuid.uuid4(), "start_date": date(2027, 1, 10), "end_date": date(2027, 1, 12)}
        with self.assertRaises(PendingLimitError):
            BookingService(bookings, listings).create_booking(tenant, data)
        self.assertEqual([call[0] for call in calls.mock_calls],
                         ["lock_tenant", "get_public_for_update", "count_pending"])
        bookings.lock_tenant.assert_called_once_with(tenant.pk)

    def test_status_change_reads_the_booking_under_lock(self) -> None:
        """Confirm, reject and cancel read the booking with get_for_update; an unknown one stops them at once."""
        for action, args in (("confirm", ()), ("reject", ()), ("cancel", ("Water damage",))):
            with self.subTest(action=action):
                bookings = mock.Mock(spec=BookingRepository)
                bookings.get_for_update.return_value = None
                booking_id = uuid.uuid4()
                with self.assertRaises(BookingNotFoundError):
                    getattr(BookingService(bookings), action)(booking_id, mock.Mock(pk=uuid.uuid4()), *args)
                bookings.get_for_update.assert_called_once_with(booking_id)
                bookings.update.assert_not_called()

    def test_unknown_booking_raises_domain_error(self) -> None:
        """The repository found nothing: BookingNotFoundError, 404 booking_not_found."""
        bookings = mock.Mock(spec=BookingRepository)
        bookings.get.return_value = None
        with self.assertRaises(BookingNotFoundError) as caught:
            BookingService(bookings).get_booking(uuid.uuid4())
        self.assertEqual((caught.exception.status_code, caught.exception.code), (404, "booking_not_found"))

    def test_real_repositories_by_default(self) -> None:
        """Without arguments the service works with the real repositories."""
        service = BookingService()
        self.assertIsInstance(service.repository, BookingRepository)
        self.assertIsInstance(service.listing_repository, ListingRepository)


class SlowOverlapRepository(BookingRepository):
    """A repository that waits after the date check: the other thread gets time to check the same dates."""

    def has_overlap(self, *args: object) -> bool:
        """Check the dates, then wait half a second before the booking is saved."""
        result = super().has_overlap(*args)
        time.sleep(0.5)
        return result


class SlowCountRepository(BookingRepository):
    """A repository that waits after counting the requests: the other thread gets time to count them too."""

    def count_pending(self, *args: object) -> int:
        """Count the waiting requests, then wait half a second before the booking is saved."""
        result = super().count_pending(*args)
        time.sleep(0.5)
        return result


@skipUnless(connection.vendor == "mysql", "SQLite has no row locks: SELECT ... FOR UPDATE is a MySQL test")
class ConcurrentBookingTests(TransactionTestCase):
    """Bookings at the same moment: the listing row lock keeps the dates, the tenant row lock keeps the limit."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def setUp(self) -> None:
        """The committed bookings queue their mails: the mail thread sends them before the tables are cleared."""
        self.addCleanup(wait_for_mails)

    def test_second_booking_of_same_dates_waits_and_gets_409(self) -> None:
        """Both threads start together; one booking is created, the other gets DatesUnavailableError."""
        listing = create_listing(owner=create_landlord())
        tenants = [create_tenant(), create_tenant("other@example.com")]
        barrier, results = threading.Barrier(2), []

        def book(tenant: object) -> None:
            data = booking_data(listing, tenant)
            fields = {"listing": listing.pk, "start_date": data["start_date"],
                      "end_date": data["end_date"]}
            try:
                barrier.wait()
                BookingService(SlowOverlapRepository()).create_booking(tenant, fields)
                results.append("created")
            except DatesUnavailableError:
                results.append("dates_unavailable")
            finally:
                connection.close()  # every thread has its own connection to the database

        threads = [threading.Thread(target=book, args=(tenant,)) for tenant in tenants]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["created", "dates_unavailable"])
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(Booking.objects.get().start_date, timezone.localdate() + timedelta(days=10))

    def test_one_tenant_cannot_pass_the_limit_with_two_requests_at_once(self) -> None:
        """Two requests already wait; two more of the same tenant at once on different listings: one gets 409."""
        owner, tenant = create_landlord(), create_tenant()
        for _ in range(MAX_PENDING_BOOKINGS - 1):
            create_booking(create_listing(owner=owner), tenant, start_in=40)
        listings = [create_listing(owner=owner), create_listing(owner=owner)]
        barrier, results = threading.Barrier(2), []

        def book(listing: Listing) -> None:
            data = booking_data(listing, tenant)
            fields = {"listing": listing.pk, "start_date": data["start_date"],
                      "end_date": data["end_date"]}
            try:
                barrier.wait()
                BookingService(SlowCountRepository()).create_booking(tenant, fields)
                results.append("created")
            except PendingLimitError:
                results.append("pending_limit_reached")
            finally:
                connection.close()  # every thread has its own connection to the database

        threads = [threading.Thread(target=book, args=(listing,)) for listing in listings]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["created", "pending_limit_reached"])
        self.assertEqual(Booking.objects.filter(tenant=tenant, status=BookingStatus.PENDING).count(),
                         MAX_PENDING_BOOKINGS)
