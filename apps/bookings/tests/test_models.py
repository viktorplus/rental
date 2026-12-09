"""Tests of the booking model: database constraints, night price and sum, clean() checks, roles, statuses."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.constants import MAX_DAYS_AHEAD, MAX_NIGHTS, REQUEST_ANSWER_HOURS
from apps.bookings.models import Booking, request_is_stale, stale_request, stay_is_over, stay_over
from apps.common.tests.factories import booking_data, create_booking, create_listing, create_user
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP

# The status table from the specification: where each status may move to.
EXPECTED_TRANSITIONS = {
    "pending": {"confirmed", "rejected", "cancelled", "expired"},
    "confirmed": {"cancelled", "completed"},
    "rejected": set(),
    "cancelled": set(),
    "completed": set(),
    "expired": set(),
}


class BookingTestCase(TestCase):
    """Common base: one listing and one tenant for the whole class."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a listing and a tenant in the tenant group."""
        cls.listing = create_listing()
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)

    def booking(self, **kwargs: Any) -> Booking:
        """Build an unsaved booking of this listing; the parameters are those of booking_data."""
        return Booking(**booking_data(self.listing, self.tenant, **kwargs))

    def assert_error_on(self, field: str, booking: Booking) -> None:
        """Check that the full check of the booking fails with an error on this field only."""
        with self.assertRaises(ValidationError) as ctx:
            booking.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {field})


class BookingConstraintTests(BookingTestCase):
    """Rules the database holds: dates, nights, night price, status, guests, cancellation time and reason."""

    def assert_rejected_by_db(self, **kwargs: Any) -> None:
        """Check that the database refuses a booking with these parameters."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.booking(**kwargs).save()

    def assert_update_rejected_by_db(self, sql: str, params: list[Any]) -> None:
        """Check that the database refuses this raw UPDATE of the bookings table."""
        create_booking(self.listing, self.tenant)
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)

    def test_table_stores_night_price_and_reason_but_no_sum(self) -> None:
        """The bookings table has price_per_night and cancellation_reason columns and no total_price column."""
        with connection.cursor() as cursor:
            columns = {column.name for column in connection.introspection.get_table_description(cursor, "bookings")}
        self.assertTrue({"price_per_night", "cancellation_reason"} <= columns)
        self.assertNotIn("total_price", columns)

    def test_end_date_must_be_after_start_date(self) -> None:
        """Check-out strictly after check-in: zero and negative nights are refused."""
        self.assert_rejected_by_db(nights=0)
        self.assert_rejected_by_db(nights=-2)

    def test_at_most_max_nights(self) -> None:
        """The database refuses more than MAX_NIGHTS nights and accepts exactly MAX_NIGHTS."""
        self.assert_rejected_by_db(nights=MAX_NIGHTS + 1)
        self.booking(nights=MAX_NIGHTS).save()

    def test_unknown_status_rejected(self) -> None:
        """The database refuses a status outside the list."""
        self.assert_rejected_by_db(status="paid")

    def test_expired_status_is_saved(self) -> None:
        """The expired status is allowed and saved."""
        booking = self.booking(start_in=-2, status=BookingStatus.EXPIRED)
        booking.save()
        booking.refresh_from_db()
        self.assertEqual(booking.status, "expired")

    def test_price_per_night_must_be_positive(self) -> None:
        """A zero night price is refused."""
        self.assert_rejected_by_db(price_per_night=0)

    def test_cancelled_at_matches_status(self) -> None:
        """The database refuses a cancelled booking without a cancellation time and a live one with it."""
        # save() aligns cancelled_at itself, so the CHECK is tested through bulk_create: it does not call save().
        for status, cancelled_at in [(BookingStatus.CANCELLED, None), (BookingStatus.PENDING, timezone.now())]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                Booking.objects.bulk_create([self.booking(status=status, cancelled_at=cancelled_at)])
        self.booking(status=BookingStatus.CANCELLED, cancelled_at=timezone.now()).save()

    def test_reason_of_not_cancelled_booking_rejected_by_db(self) -> None:
        """The database refuses a cancellation reason of a booking that is not cancelled, even from raw SQL."""
        self.assert_update_rejected_by_db("UPDATE bookings SET cancellation_reason = %s", ["Owner request"])

    def test_guests_between_1_and_20(self) -> None:
        """From MIN_GUESTS to MAX_GUESTS guests: the bounds pass, values beyond them do not."""
        self.assert_rejected_by_db(guests=0)
        self.assert_rejected_by_db(guests=21)
        self.booking(guests=1).save()
        self.booking(guests=20).save()

    def test_factory_sets_cancelled_at_for_cancelled_booking(self) -> None:
        """The factory creates a cancelled booking through save(), so the cancellation time is already set."""
        booking = create_booking(self.listing, self.tenant, status=BookingStatus.CANCELLED)
        self.assertIsNotNone(booking.cancelled_at)

    def test_listing_with_bookings_cannot_be_hard_deleted(self) -> None:
        """A listing that has bookings cannot be deleted for real."""
        create_booking(self.listing, self.tenant)
        with self.assertRaises(ProtectedError):
            self.listing.hard_delete()


class BookingPriceTests(BookingTestCase):
    """The night price is stored, the number of nights and the sum are counted."""

    def test_total_price_is_night_price_times_nights(self) -> None:
        """Three nights at 80.50 make 241.50."""
        booking = self.booking(nights=3, price_per_night=Decimal("80.50"))
        self.assertEqual((booking.nights, booking.total_price), (3, Decimal("241.50")))

    def test_sum_is_none_while_data_is_missing(self) -> None:
        """Without dates there are no nights and no sum; without a night price there is no sum."""
        self.assertEqual((Booking().nights, Booking().total_price), (None, None))
        self.assertIsNone(self.booking(price_per_night=None).total_price)

    def test_sum_keeps_night_price_when_listing_price_changes(self) -> None:
        """The owner raises the listing price later: the sum of a saved booking stays the same."""
        booking = create_booking(self.listing, self.tenant, nights=3)
        self.listing.price = 200
        self.listing.save()
        booking.refresh_from_db()
        self.assertEqual(booking.total_price, Decimal("240.00"))

    def test_booking_without_sum_passes_full_clean(self) -> None:
        """A booking built from listing, tenant, dates and night price passes the full check: no sum is asked."""
        self.booking().full_clean()


class BookingCleanTests(BookingTestCase):
    """clean(): dates of every booking, check-in, guests and status of a new one, cancellation fields aligned."""

    def test_new_booking_cannot_start_in_the_past(self) -> None:
        """Check-in yesterday is refused with an error on start_date."""
        self.assert_error_on("start_date", self.booking(start_in=-1))

    def test_new_booking_can_start_today(self) -> None:
        """Check-in today is allowed."""
        self.booking(start_in=0).full_clean()

    def test_new_booking_not_further_than_max_days_ahead(self) -> None:
        """Check-in in MAX_DAYS_AHEAD days is allowed, one day later is not."""
        self.booking(start_in=MAX_DAYS_AHEAD).full_clean()
        self.assert_error_on("start_date", self.booking(start_in=MAX_DAYS_AHEAD + 1))

    def test_check_out_after_check_in_for_new_and_saved_booking(self) -> None:
        """Check-out not after check-in is an error on end_date, both for a new and for a saved booking."""
        self.assert_error_on("end_date", self.booking(nights=0))
        booking = create_booking(self.listing, self.tenant)
        booking.end_date = booking.start_date
        self.assert_error_on("end_date", booking)

    def test_max_nights_for_new_and_saved_booking(self) -> None:
        """More than MAX_NIGHTS nights is an error on end_date, both for a new and for a saved booking."""
        self.assert_error_on("end_date", self.booking(nights=MAX_NIGHTS + 1))
        booking = create_booking(self.listing, self.tenant)
        booking.end_date = booking.start_date + timedelta(days=MAX_NIGHTS + 1)
        self.assert_error_on("end_date", booking)

    def test_saved_past_booking_passes_full_clean(self) -> None:
        """A saved booking with past dates passes the check: check-in is checked for new bookings only."""
        booking = create_booking(self.listing, self.tenant, start_in=-20, nights=5, status=BookingStatus.CONFIRMED)
        booking.status = BookingStatus.COMPLETED
        booking.full_clean()

    def test_more_guests_than_listing_accepts_reported_on_guests(self) -> None:
        """More guests than the listing accepts is an error on the guests field."""
        self.booking(guests=self.listing.max_guests).full_clean()
        self.assert_error_on("guests", self.booking(guests=self.listing.max_guests + 1))

    def test_new_booking_must_be_pending(self) -> None:
        """A new booking in any status but pending is an error on the status field."""
        for status in set(BookingStatus.values) - {"pending"}:
            with self.subTest(status=status):
                self.assert_error_on("status", self.booking(status=status))

    def test_full_clean_clears_cancellation_of_not_cancelled_booking(self) -> None:
        """full_clean() of a booking that is not cancelled passes and clears its cancellation time and reason."""
        booking = self.booking(cancellation_reason="Owner request", cancelled_at=timezone.now())
        booking.full_clean()
        self.assertEqual((booking.cancelled_at, booking.cancellation_reason), (None, ""))

    def test_clean_without_tenant_and_listing_does_not_fail(self) -> None:
        """A partial booking with dates only passes clean(): this is how a serializer checks it."""
        start = timezone.localdate() + timedelta(days=5)
        Booking(start_date=start, end_date=start + timedelta(days=2)).clean()


class BookingTransitionTests(BookingTestCase):
    """A saved booking changes its status only along the ALLOWED_TRANSITIONS table."""

    def saved_booking(self, status: str, start_in: int = 10) -> Booking:
        """Create a booking in this status, check-in start_in days from today, and read it back."""
        return Booking.objects.get(pk=create_booking(self.listing, self.tenant, start_in, status=status).pk)

    def test_table_is_class_attribute_with_final_statuses(self) -> None:
        """The table is a class attribute: pending and confirmed lead on, the other four statuses are final."""
        self.assertEqual({old: set(new) for old, new in Booking.ALLOWED_TRANSITIONS.items()}, EXPECTED_TRANSITIONS)

    def test_allowed_transitions_pass(self) -> None:
        """Every change listed in the table passes full_clean(), the change to cancelled included."""
        for old, allowed in EXPECTED_TRANSITIONS.items():
            for new in allowed:
                with self.subTest(old=old, new=new):
                    # A stay is completed after its check-out day: this one ended yesterday.
                    booking = self.saved_booking(old, start_in=-4 if new == BookingStatus.COMPLETED else 10)
                    booking.status = new
                    booking.full_clean()

    def test_forbidden_transitions_fail_on_status(self) -> None:
        """Every change missing from the table, including any change out of a final status, fails on status."""
        for old, allowed in EXPECTED_TRANSITIONS.items():
            for new in set(EXPECTED_TRANSITIONS) - allowed - {old}:
                with self.subTest(old=old, new=new):
                    booking = self.saved_booking(old)
                    booking.status = new
                    with self.assertRaises(ValidationError) as ctx:
                        booking.full_clean()
                    self.assertEqual(set(ctx.exception.message_dict), {"status"})

    def test_forbidden_change_keeps_cancellation_fields(self) -> None:
        """A refused change out of cancelled leaves the cancellation time and reason of the object as they were."""
        booking = self.saved_booking(BookingStatus.CANCELLED)
        Booking.objects.filter(pk=booking.pk).update(cancellation_reason="Owner request")
        booking.refresh_from_db()
        cancelled_at = booking.cancelled_at
        booking.status = BookingStatus.CONFIRMED
        with self.assertRaises(ValidationError) as ctx:
            booking.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"status"})
        self.assertEqual((booking.cancelled_at, booking.cancellation_reason), (cancelled_at, "Owner request"))

    def test_cancelling_saved_booking_passes_full_clean(self) -> None:
        """A saved booking switched to cancelled, with or without a reason, passes full_clean() and keeps the time."""
        for status in (BookingStatus.PENDING, BookingStatus.CONFIRMED):
            for reason in ("", "Owner request"):
                with self.subTest(status=status, reason=reason):
                    booking = self.saved_booking(status)
                    booking.status = BookingStatus.CANCELLED
                    booking.cancellation_reason = reason
                    booking.full_clean()
                    booking.save()
                    booking.refresh_from_db()
                    self.assertIsNotNone(booking.cancelled_at)
                    self.assertEqual(booking.cancellation_reason, reason)

    def test_completed_only_once_the_check_out_day_has_come(self) -> None:
        """A confirmed stay becomes completed on its check-out day and later, not while it is ahead or going on."""
        # Three nights by default: check-out three days after check-in.
        for start_in, allowed in ((-3, True), (-5, True), (-2, False), (10, False)):
            with self.subTest(start_in=start_in):
                booking = self.saved_booking(BookingStatus.CONFIRMED, start_in=start_in)
                booking.status = BookingStatus.COMPLETED
                if allowed:
                    booking.full_clean()
                    continue
                with self.assertRaises(ValidationError) as ctx:
                    booking.full_clean()
                self.assertEqual(set(ctx.exception.message_dict), {"status"})

    def test_stay_over_query_and_python_forms_agree(self) -> None:
        """stay_is_over() and the query stay_over() pick the same bookings: before, on and after the check-out day."""
        today = timezone.localdate()
        # Three nights by default: check-out one day ahead, today, one day ago.
        found = []
        for start_in in (-2, -3, -4):
            booking = self.saved_booking(BookingStatus.CONFIRMED, start_in=start_in)
            picked = Booking.objects.filter(stay_over(today), pk=booking.pk).exists()
            found.append((picked, stay_is_over(booking.end_date, today)))
        self.assertEqual(found, [(False, False), (True, True), (True, True)])

    def test_stale_request_query_and_python_forms_agree(self) -> None:
        """request_is_stale() and the query stale_request() pick the same requests: by the answer time and the day."""
        now = timezone.now()
        answer_time = timedelta(hours=REQUEST_ANSWER_HOURS)
        table = [
            # check-in in days, age of the request, stale
            (10, timedelta(0), False),
            (10, answer_time - timedelta(minutes=1), False),
            (10, answer_time, True),
            (0, answer_time - timedelta(minutes=1), False),  # the check-in day itself, within the answer time
            (-1, timedelta(0), True),  # the check-in day has passed
        ]
        found = []
        for start_in, age, _stale in table:
            booking = self.saved_booking(BookingStatus.PENDING, start_in=start_in)
            Booking.objects.filter(pk=booking.pk).update(created_at=now - age)
            booking.refresh_from_db()
            picked = Booking.objects.filter(stale_request(now), pk=booking.pk).exists()
            found.append((picked, request_is_stale(booking.start_date, booking.created_at, now)))
        self.assertEqual(found, [(stale, stale) for _start_in, _age, stale in table])

    def test_unchanged_final_status_passes(self) -> None:
        """A booking in a final status stays editable while its status does not change."""
        booking = self.saved_booking(BookingStatus.REJECTED)
        booking.guests = 2
        booking.full_clean()


class BookingCancelTests(BookingTestCase):
    """save() keeps the cancellation time and reason in line with the status."""

    def cancel(self, booking: Booking, reason: str = "") -> None:
        """Cancel the booking through save() with update_fields, as a service will do it."""
        booking.status = BookingStatus.CANCELLED
        booking.cancellation_reason = reason
        booking.save(update_fields=["status", "cancelled_at", "cancellation_reason", "updated_at"])

    def test_cancel_by_save_sets_cancelled_at_and_keeps_reason(self) -> None:
        """Cancelling through save() sets the cancellation time and stores the reason without a full check."""
        booking = create_booking(self.listing, self.tenant)
        self.cancel(booking, reason="Owner request")
        booking.refresh_from_db()
        self.assertEqual((booking.status, booking.cancellation_reason), (BookingStatus.CANCELLED, "Owner request"))
        self.assertIsNotNone(booking.cancelled_at)

    def test_saving_again_keeps_cancelled_at(self) -> None:
        """Saving a cancelled booking again does not move the cancellation time."""
        booking = create_booking(self.listing, self.tenant)
        self.cancel(booking)
        cancelled_at = booking.cancelled_at
        booking.save()
        booking.refresh_from_db()
        self.assertEqual(booking.cancelled_at, cancelled_at)

    def test_leaving_cancelled_clears_time_and_reason(self) -> None:
        """When a booking stops being cancelled (save() past clean()), the time and the reason are cleared."""
        booking = create_booking(self.listing, self.tenant)
        self.cancel(booking, reason="Owner request")
        booking.status = BookingStatus.PENDING
        booking.save()
        booking.refresh_from_db()
        self.assertEqual((booking.cancelled_at, booking.cancellation_reason), (None, ""))

    def test_reason_limit_counts_characters_not_bytes(self) -> None:
        """500 Cyrillic letters fit the reason and come back unchanged; 501 fail the full check on the reason."""
        booking = create_booking(self.listing, self.tenant)
        self.cancel(booking, reason="ж" * 500)
        booking.refresh_from_db()
        booking.full_clean()
        self.assertEqual(booking.cancellation_reason, "ж" * 500)
        booking.cancellation_reason += "ж"
        with self.assertRaises(ValidationError) as ctx:
            booking.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"cancellation_reason"})


class BookingStrTests(BookingTestCase):
    """The booking text does not go to the database."""

    def test_str_shows_dates_and_status_without_queries(self) -> None:
        """str() of a loaded booking makes no queries and does not show the listing."""
        booking = Booking.objects.get(pk=create_booking(self.listing, self.tenant).pk)
        with self.assertNumQueries(0):
            text = str(booking)
        self.assertIn(f"{booking.start_date}", text)
        self.assertIn("Pending", text)
        self.assertNotIn(self.listing.title, text)


class BookingRoleTests(BookingTestCase):
    """Roles in clean(): nobody books their own housing, only a user with the tenant permission books."""

    def test_tenant_can_book_foreign_listing(self) -> None:
        """A tenant of someone else's listing passes the check."""
        self.booking().full_clean()

    def test_owner_cannot_book_own_listing(self) -> None:
        """The listing owner, even with the tenant permission, does not book their own housing: error on listing."""
        owner = self.listing.owner
        owner.groups.add(*self.tenant.groups.all())
        self.assert_error_on("listing", Booking(**booking_data(self.listing, owner)))

    def test_user_without_tenant_permission_cannot_book(self) -> None:
        """A user without the bookings.add_booking permission does not book: error on tenant."""
        landlord = create_user("landlord@example.com", LANDLORD_GROUP)
        self.assert_error_on("tenant", Booking(**booking_data(self.listing, landlord)))

    def test_landlord_with_tenant_role_can_book_foreign_listing(self) -> None:
        """A landlord who is also a tenant books someone else's housing."""
        both = create_user("both@example.com", LANDLORD_GROUP, TENANT_GROUP)
        Booking(**booking_data(self.listing, both)).full_clean()

    def test_superuser_passes_role_checks(self) -> None:
        """A superuser passes the role checks: they have every permission."""
        admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin",
                                                          last_name="User")
        Booking(**booking_data(self.listing, admin)).full_clean()

    def test_roles_checked_only_for_new_booking(self) -> None:
        """A saved booking stays valid even when its tenant has lost the role."""
        booking = create_booking(self.listing, self.tenant)
        self.tenant.groups.clear()
        Booking.objects.get(pk=booking.pk).full_clean()
