"""Tests of the booking status actions: confirm, reject and cancel by the rules of the transition table."""

import uuid
from datetime import timedelta
from typing import Any

from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.constants import CANCELLATION_DEADLINE_DAYS, REQUEST_ANSWER_HOURS
from apps.bookings.models import Booking
from apps.bookings.tests.test_api import BookingApiTestCase
from apps.common.tests.factories import bearer, create_booking
from apps.users.models import User


class BookingStatusTestCase(BookingApiTestCase):
    """The common start of the status tests and a helper that sends one action."""

    def act(self, user: User | None, booking: Booking, action: str, **data: Any) -> Any:
        """Send POST bookings/{pk}/<action>/ as this user (None: without login)."""
        return self.client.post(f"/api/v1/bookings/{booking.pk}/{action}/", data, format="json",
                                **(bearer(user) if user else {}))

    def booking(self, status: str = BookingStatus.PENDING, start_in: int = 10, nights: int = 3) -> Booking:
        """Create a booking of the tenant on the landlord's listing."""
        return create_booking(self.listing, self.tenant, start_in=start_in, nights=nights, status=status)


class BookingTransitionTests(BookingStatusTestCase):
    """Each action from each status: the move of the table, or 409 invalid_status_transition."""

    def test_every_action_from_every_status(self) -> None:
        """The answer of confirm, reject, tenant's cancel and landlord's cancel to a booking in each status."""
        ok = {
            # status: actions that move it, with the new status
            BookingStatus.PENDING: {"confirm": "confirmed", "reject": "rejected", "tenant cancel": "cancelled"},
            BookingStatus.CONFIRMED: {"tenant cancel": "cancelled", "landlord cancel": "cancelled"},
        }
        actions = {
            "confirm": (lambda: self.landlord, "confirm", {}),
            "reject": (lambda: self.landlord, "reject", {}),
            "tenant cancel": (lambda: self.tenant, "cancel", {}),
            "landlord cancel": (lambda: self.landlord, "cancel", {"reason": "Water damage"}),
        }
        for status in BookingStatus.values:
            for name, (user, action, data) in actions.items():
                with self.subTest(status=status, action=name):
                    booking = self.booking(status)
                    expected = ok.get(status, {}).get(name)
                    if expected:
                        response = self.act(user(), booking, action, **data)
                        self.assertEqual((response.status_code, response.json()["status"]), (200, expected))
                    else:
                        with self.assertLogs("apps.common.errors", "WARNING"):
                            response = self.act(user(), booking, action, **data)
                        self.assert_error(response, 409, "invalid_status_transition")
                        booking.refresh_from_db()
                        self.assertEqual(booking.status, status)

    def test_request_after_check_in_day_cannot_be_confirmed(self) -> None:
        """A request whose check-in day has passed: confirm is 409 booking_expired; on the check-in day it is 200."""
        stale = self.booking(start_in=-1)
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.act(self.landlord, stale, "confirm"), 409, "booking_expired")
        self.assertEqual(self.act(self.landlord, self.booking(start_in=0), "confirm").json()["status"], "confirmed")

    def test_request_after_answer_time_cannot_be_confirmed(self) -> None:
        """REQUEST_ANSWER_HOURS after the request came, confirm is 409 booking_expired, even with check-in ahead."""
        late = self.booking(start_in=30)
        Booking.objects.filter(pk=late.pk).update(created_at=timezone.now() - timedelta(hours=REQUEST_ANSWER_HOURS))
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assert_error(self.act(self.landlord, late, "confirm"), 409, "booking_expired")
        late.refresh_from_db()
        self.assertEqual(late.status, BookingStatus.PENDING)


class BookingCancelTests(BookingStatusTestCase):
    """Who cancels until when and with which reason."""

    def test_deadlines(self) -> None:
        """A tenant cancels until the day before check-in, a landlord until the check-in day; not during the stay."""
        table = [
            # who, status, check-in in days, nights, status code
            ("tenant", BookingStatus.PENDING, 1, 3, 200),
            ("tenant", BookingStatus.PENDING, 0, 3, 409),
            ("tenant", BookingStatus.CONFIRMED, 1, 3, 200),
            ("tenant", BookingStatus.CONFIRMED, 0, 3, 409),
            ("tenant", BookingStatus.CONFIRMED, -1, 3, 409),
            ("landlord", BookingStatus.CONFIRMED, 1, 3, 200),
            ("landlord", BookingStatus.CONFIRMED, 0, 3, 409),
            ("landlord", BookingStatus.CONFIRMED, -1, 3, 409),
        ]
        for who, status, start_in, nights, code in table:
            with self.subTest(who=who, status=status, start_in=start_in):
                booking = self.booking(status, start_in, nights)
                user = self.tenant if who == "tenant" else self.landlord
                if code == 200:
                    response = self.act(user, booking, "cancel", reason="Water damage")
                    self.assertEqual((response.status_code, response.json()["status"]), (200, "cancelled"))
                else:
                    with self.assertLogs("apps.common.errors", "WARNING"):
                        response = self.act(user, booking, "cancel", reason="Water damage")
                    self.assert_error(response, 409, "cancellation_deadline_passed")

    def test_landlord_must_give_a_reason(self) -> None:
        """A landlord without a reason, with an empty one or with spaces only: 400 cancellation_reason_required."""
        booking = self.booking(BookingStatus.CONFIRMED)
        with self.assertLogs("apps.common.errors", "WARNING"):
            for data in ({}, {"reason": ""}, {"reason": "   "}):
                with self.subTest(data=data):
                    self.assert_error(self.act(self.landlord, booking, "cancel", **data), 400,
                                      "cancellation_reason_required")
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.CONFIRMED)

    def test_tenant_reason_is_optional(self) -> None:
        """A tenant cancels without a reason: 200, the reason stays empty, the cancellation time is set."""
        body = self.act(self.tenant, self.booking(), "cancel").json()
        self.assertEqual((body["status"], body["cancellation_reason"]), ("cancelled", ""))
        self.assertIsNotNone(body["cancelled_at"])

    def test_checks_run_in_order(self) -> None:
        """The transition first, then the deadline, then the reason: each case fails several checks at once."""
        table = [
            # a landlord without a reason; the expected answer is the first failed check
            (BookingStatus.PENDING, 10, 409, "invalid_status_transition"),  # pending + no reason
            (BookingStatus.CONFIRMED, 0, 409, "cancellation_deadline_passed"),  # check-in day + no reason
        ]
        with self.assertLogs("apps.common.errors", "WARNING"):
            for status, start_in, code, error in table:
                with self.subTest(status=status, start_in=start_in):
                    self.assert_error(self.act(self.landlord, self.booking(status, start_in), "cancel"), code, error)

    def test_tenant_sees_cancellation_and_reason_in_card(self) -> None:
        """The landlord cancels with a reason: the card of the tenant shows the status, the time and the reason."""
        booking = self.booking(BookingStatus.CONFIRMED)
        self.act(self.landlord, booking, "cancel", reason="Water damage in the bathroom")
        body = self.client.get(f"/api/v1/bookings/{booking.pk}/", **bearer(self.tenant)).json()
        self.assertEqual((body["status"], body["cancellation_reason"]), ("cancelled", "Water damage in the bathroom"))
        self.assertIsNotNone(body["cancelled_at"])

    def test_can_cancel_says_whether_the_cancel_passes(self) -> None:
        """can_cancel in the card of each side is true exactly when its cancel with a reason is 200."""
        sides = {"tenant": self.tenant, "landlord": self.landlord}
        days = (-1, 0, CANCELLATION_DEADLINE_DAYS - 1, CANCELLATION_DEADLINE_DAYS, CANCELLATION_DEADLINE_DAYS + 1, 10)
        for status in BookingStatus.values:
            for start_in in sorted(set(days)):
                for who, user in sides.items():
                    with self.subTest(status=status, start_in=start_in, who=who):
                        booking = self.booking(status, start_in)
                        card = self.client.get(f"/api/v1/bookings/{booking.pk}/", **bearer(user)).json()
                        logs = (self.assertNoLogs if card["can_cancel"] else self.assertLogs)("apps.common.errors",
                                                                                              "WARNING")
                        with logs:
                            response = self.act(user, booking, "cancel", reason="Water damage")
                        self.assertEqual(response.status_code == 200, card["can_cancel"], response.json())

    def test_tenant_can_cancel_until_the_deadline(self) -> None:
        """The tenant's card: can_cancel is true CANCELLATION_DEADLINE_DAYS days before check-in, false a day later."""
        for start_in, expected in ((CANCELLATION_DEADLINE_DAYS, True), (CANCELLATION_DEADLINE_DAYS - 1, False)):
            with self.subTest(start_in=start_in):
                booking = self.booking(BookingStatus.CONFIRMED, start_in)
                card = self.client.get(f"/api/v1/bookings/{booking.pk}/", **bearer(self.tenant)).json()
                self.assertIs(card["can_cancel"], expected)

    def test_reason_longer_than_limit_is_400(self) -> None:
        """A reason longer than 500 characters: 400 invalid with fields.reason."""
        response = self.act(self.landlord, self.booking(BookingStatus.CONFIRMED), "cancel", reason="x" * 501)
        self.assert_error(response, 400, "invalid")
        self.assertEqual(list(response.json()["fields"]), ["reason"])


class BookingActionAccessTests(BookingStatusTestCase):
    """Who may send which action."""

    def test_who_may_act(self) -> None:
        """Confirm and reject: the landlord of the listing; cancel: the two sides; anyone else 403, no login 401."""
        table = [
            # who, action, status, code
            (self.tenant, "confirm", 403, "permission_denied"),
            (self.other_landlord, "confirm", 403, "not_your_booking"),
            (self.other_landlord, "reject", 403, "not_your_booking"),
            (self.other_tenant, "cancel", 403, "not_your_booking"),
            (self.other_landlord, "cancel", 403, "not_your_booking"),
            (None, "confirm", 401, "not_authenticated"),
            (None, "cancel", 401, "not_authenticated"),
        ]
        booking = self.booking()
        for user, action, status, code in table:
            with self.subTest(user=user and user.email, action=action):
                self.assert_error(self.act(user, booking, action), status, code)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.PENDING)

    def test_unknown_booking_is_404(self) -> None:
        """An unknown pk: 404 booking_not_found for every action."""
        unknown = Booking(pk=uuid.uuid4())
        with self.assertLogs("apps.common.errors", "WARNING"):
            for action in ("confirm", "reject", "cancel"):
                with self.subTest(action=action):
                    self.assert_error(self.act(self.landlord, unknown, action), 404, "booking_not_found")

    def test_actions_take_post_only(self) -> None:
        """GET of an action address: 405 method_not_allowed."""
        response = self.client.get(f"/api/v1/bookings/{self.booking().pk}/confirm/", **bearer(self.landlord))
        self.assert_error(response, 405, "method_not_allowed")
