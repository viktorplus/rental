"""Tests of the booking mails: who gets which mail, what it shows, a failing mail server and the mail settings."""

import importlib
import os
from concurrent.futures import ThreadPoolExecutor
from smtplib import SMTPException
from threading import Barrier, Event, current_thread
from typing import Any
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, TransactionTestCase
from django.utils import translation

import config.settings
from apps.bookings.choices import BookingStatus
from apps.bookings.errors import InvalidStatusTransitionError
from apps.bookings.models import Booking
from apps.bookings.services import BookingService
from apps.bookings.services.notifications import notify_booking_party
from apps.common.tests.factories import (
    bearer,
    booking_data,
    create_booking,
    create_landlord,
    create_listing,
    create_tenant,
)
from apps.users.tests.test_confirmation import deliver_mails, wait_for_mails

LOCMEM_SEND = "django.core.mail.backends.locmem.EmailBackend.send_messages"


class BookingMailTestCase(TestCase):
    """A landlord with a listing and a tenant with their own names: the mails must not show what the API hides."""

    @classmethod
    def setUpTestData(cls) -> None:
        """The landlord Lena Owner and the tenant Tom Guest."""
        cls.landlord = create_landlord("landlord@example.com")
        cls.landlord.first_name, cls.landlord.last_name = "Lena", "Owner"
        cls.landlord.save()
        cls.listing = create_listing(owner=cls.landlord, title="Altbau in Mitte")
        cls.tenant = create_tenant("tenant@example.com")
        cls.tenant.first_name, cls.tenant.last_name = "Tom", "Guest"
        cls.tenant.save()

    def setUp(self) -> None:
        """The mail thread gets nothing: the tests send the queue themselves with deliver_mails()."""
        self.enterContext(mock.patch("apps.users.services.mails.MAILER"))

    def send(self, action: str, *args: Any) -> list[mail.EmailMessage]:
        """Run a BookingService method, let the transaction commit and return the mails it sent."""
        with self.captureOnCommitCallbacks(execute=True):
            getattr(BookingService(), action)(*args)
        deliver_mails()
        return mail.outbox


class BookingMailRecipientTests(BookingMailTestCase):
    """Each booking event mails the other side, once, after the commit."""

    def test_new_booking_mails_the_landlord(self) -> None:
        """A new request: one mail to the landlord with the listing, the dates and the guests, without the name."""
        data = {**booking_data(self.listing, self.tenant), "listing": self.listing.pk}
        del data["tenant"], data["price_per_night"]
        outbox = self.send("create_booking", self.tenant, data)
        self.assertEqual(len(outbox), 1)
        message = outbox[0]
        self.assertEqual(message.to, ["landlord@example.com"])
        self.assertIn("Altbau in Mitte", message.body)
        self.assertIn(str(data["start_date"]), message.body)
        # The name of a pending request is hidden in the API (tenant_name is null), so it is hidden in the mail too.
        self.assertNotIn("Tom", message.body)

    def test_answers_and_landlord_cancellation_mail_the_tenant(self) -> None:
        """Confirm, reject and a landlord's cancellation: one mail to the tenant each, name as tenant_name."""
        cases = (
            ("confirm", BookingStatus.PENDING, (), "Tom Guest"),
            ("reject", BookingStatus.PENDING, (), "-"),
            ("cancel", BookingStatus.CONFIRMED, ("The roof leaks",), "-"),
        )
        for action, status, extra, name in cases:
            with self.subTest(action):
                mail.outbox = []
                booking = create_booking(self.listing, self.tenant, status=status)
                outbox = self.send(action, booking.pk, self.landlord, *extra)
                self.assertEqual(len(outbox), 1)
                self.assertEqual(outbox[0].to, ["tenant@example.com"])
                self.assertIn("Altbau in Mitte", outbox[0].body)
                self.assertIn(f"Tenant: {name}\n", outbox[0].body)
                for text in extra:
                    self.assertIn(text, outbox[0].body)

    def test_tenant_cancellation_mails_the_landlord(self) -> None:
        """The tenant cancels a confirmed booking: one mail to the landlord, no name."""
        booking = create_booking(self.listing, self.tenant, status=BookingStatus.CONFIRMED)
        outbox = self.send("cancel", booking.pk, self.tenant)
        self.assertEqual(len(outbox), 1)
        self.assertEqual(outbox[0].to, ["landlord@example.com"])
        self.assertNotIn("Tom", outbox[0].body)

    def test_mail_is_in_the_language_of_the_site(self) -> None:
        """The landlord confirms on a German page: the tenant gets the mail in LANGUAGE_CODE, not in German."""
        # The request leaves its language active in the thread: the next test starts with the old one.
        self.addCleanup(translation.activate, translation.get_language())
        for language, title in (("en", "Flat in Mitte"), ("de", "Wohnung in Mitte")):
            self.listing.translations.create(language=language, title=title, description=title)
        booking = create_booking(self.listing, self.tenant)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f"/api/v1/bookings/{booking.pk}/confirm/", headers={"accept-language": "de"},
                                        **bearer(self.landlord))
        deliver_mails()
        self.assertEqual((response.json()["listing_title"], response["Content-Language"]), ("Wohnung in Mitte", "de"))
        self.assertEqual(mail.outbox[0].subject, "Booking confirmed: Flat in Mitte")
        self.assertIn("Listing: Flat in Mitte\n", mail.outbox[0].body)

    def test_simultaneous_mails_keep_the_language_of_each_request(self) -> None:
        """Two requests in different languages mail at the same moment: each one goes on in its own language."""
        booking = create_booking(self.listing, self.tenant)
        data = dict.fromkeys(("listing_title", "start_date", "end_date", "guests", "tenant_name", "status",
                              "cancellation_reason"), "")
        # Both threads are inside notify_booking_party() before either leaves it.
        both_inside = Barrier(2, timeout=10)

        def notify(language: str) -> str:
            translation.activate(language)
            notify_booking_party(booking, self.tenant)
            return translation.get_language()

        # No database in the threads: they would not see the rows of the test transaction.
        with (mock.patch("apps.bookings.services.notifications.BookingSerializer", return_value=mock.Mock(data=data)),
              mock.patch("apps.bookings.services.notifications.queue_mail", side_effect=lambda *_: both_inside.wait()),
              self.assertNoLogs("apps", "ERROR"), ThreadPoolExecutor(2) as pool):
            self.assertEqual(list(pool.map(notify, ("ru", "de"))), ["ru", "de"])

    def test_no_mail_before_the_commit_or_after_a_failed_rule(self) -> None:
        """The mail waits for the commit; a rejected status change sends nothing."""
        booking = create_booking(self.listing, self.tenant, status=BookingStatus.REJECTED)
        with self.captureOnCommitCallbacks() as callbacks:
            BookingService().cancel(create_booking(self.listing, self.tenant).pk, self.tenant)
        self.assertEqual((len(callbacks), mail.outbox), (1, []))
        with self.captureOnCommitCallbacks(execute=True), self.assertRaises(InvalidStatusTransitionError):
            BookingService().confirm(booking.pk, self.landlord)
        self.assertEqual(mail.outbox, [])

    def test_line_break_in_the_title_is_a_space_in_the_subject(self) -> None:
        """A mail subject is one line: the mail about a listing with a line break in its title is sent."""
        listing = create_listing(owner=self.landlord, title="Altbau\nin Mitte")
        booking = create_booking(listing, self.tenant, status=BookingStatus.CONFIRMED)
        self.assertIn("Altbau in Mitte", self.send("cancel", booking.pk, self.tenant)[0].subject)

    def test_mail_shows_no_ids_and_no_other_emails(self) -> None:
        """No UUID of the booking or the people and no email of the other side in the subject or the body."""
        booking = create_booking(self.listing, self.tenant, status=BookingStatus.CONFIRMED)
        message = self.send("cancel", booking.pk, self.tenant)[0]
        text = message.subject + message.body
        for hidden in (booking.pk, self.listing.pk, self.tenant.pk, self.landlord.pk, "tenant@example.com"):
            self.assertNotIn(str(hidden), text)


class BookingMailFailureTests(BookingMailTestCase):
    """A failing mail server is written to the log; the booking and the answer of the API stay as they were."""

    def test_failing_mail_server_does_not_break_the_booking(self) -> None:
        """POST /bookings/ with a failing backend: 201, the booking is saved, the log apps has an ERROR record."""
        failures = {"SMTPException": SMTPException("421 service not available"),
                    "OSError": OSError("connection refused")}
        for name, error in failures.items():
            with self.subTest(name):
                Booking.objects.all().delete()
                data = booking_data(self.listing, self.tenant)
                body = {"listing": str(self.listing.pk), "start_date": str(data["start_date"]),
                        "end_date": str(data["end_date"]), "guests": 1}
                backend = mock.patch("django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=error)
                with backend, self.assertLogs("apps", "ERROR") as logs:
                    with self.captureOnCommitCallbacks(execute=True):
                        response = self.client.post("/api/v1/bookings/", body, content_type="application/json",
                                                    **bearer(self.tenant))
                    deliver_mails()
                self.assertEqual(response.status_code, 201)
                self.assertTrue(Booking.objects.filter(pk=response.json()["id"]).exists())
                self.assertIn("mail", logs.output[0])

    def test_failure_before_the_sending_does_not_break_the_booking(self) -> None:
        """The data of the mail cannot be built: 201, the log apps has an ERROR record."""
        data = booking_data(self.listing, self.tenant)
        body = {"listing": str(self.listing.pk), "start_date": str(data["start_date"]),
                "end_date": str(data["end_date"]), "guests": 1}
        with (mock.patch("apps.bookings.services.notifications.BookingSerializer", side_effect=ValueError("no data")),
              self.assertLogs("apps", "ERROR") as logs, self.captureOnCommitCallbacks(execute=True)):
            response = self.client.post("/api/v1/bookings/", body, content_type="application/json",
                                        **bearer(self.tenant))
        self.assertEqual(response.status_code, 201)
        self.assertIn("mail", logs.output[0])


class BookingMailThreadTests(TransactionTestCase):
    """A booking commits its mail to the queue; the mail thread sends it after the answer."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def setUp(self) -> None:
        """Clear the cache: the request limits keep their counters there."""
        cache.clear()

    def test_booking_answer_does_not_wait_for_the_mail(self) -> None:
        """POST /bookings/ with a slow mail server: the 201 comes first, the mail goes after it from another thread."""
        listing = create_listing(owner=create_landlord("landlord@example.com"))
        tenant = create_tenant()
        release, senders = Event(), []

        def slow_send(backend: Any, messages: list[mail.EmailMessage]) -> int:
            """Hold the mail until the test lets it go; the timeout only keeps a broken test from hanging."""
            senders.append(current_thread())
            release.wait(timeout=5)
            mail.outbox.extend(messages)
            return len(messages)

        data = booking_data(listing, tenant)
        body = {"listing": str(listing.pk), "start_date": str(data["start_date"]), "end_date": str(data["end_date"]),
                "guests": 1}
        with mock.patch(LOCMEM_SEND, autospec=True, side_effect=slow_send):
            response = self.client.post("/api/v1/bookings/", body, content_type="application/json", **bearer(tenant))
            self.assertEqual((response.status_code, mail.outbox), (201, []))
            release.set()
            wait_for_mails()
        self.assertEqual([message.to for message in mail.outbox], [["landlord@example.com"]])
        self.assertNotIn(current_thread(), senders)


class MailSettingsTests(TestCase):
    """MAILERS: the console without SMTP_HOST, the SMTP server from the .env variables with it."""

    @staticmethod
    def mailers(variables: dict[str, str]) -> dict[str, Any]:
        """Read config/settings.py again with these environment variables and return its MAILERS."""
        try:
            with mock.patch.dict(os.environ, variables):
                return importlib.reload(config.settings).MAILERS
        finally:
            importlib.reload(config.settings)

    def test_console_without_smtp_host(self) -> None:
        """An empty SMTP_HOST leaves the console backend."""
        default = self.mailers({"SMTP_HOST": ""})["default"]
        self.assertEqual(default["BACKEND"], "django.core.mail.backends.console.EmailBackend")

    def test_smtp_with_smtp_host(self) -> None:
        """SMTP_HOST set: the SMTP backend with the host, the user and the password in OPTIONS."""
        # A real server needs a sender: without DEFAULT_FROM_EMAIL the settings refuse to load.
        variables = {"SMTP_HOST": "smtp.example.com", "SMTP_USER": "user", "SMTP_PASSWORD": "pass",
                     "DEFAULT_FROM_EMAIL": "Rental <noreply@example.com>", "SMTP_PORT": "587"}
        default = self.mailers(variables)["default"]
        self.assertEqual(default["BACKEND"], "django.core.mail.backends.smtp.EmailBackend")
        keys = ("host", "port", "username", "password", "use_tls", "use_ssl")
        self.assertEqual({key: default["OPTIONS"][key] for key in keys},
                         {"host": "smtp.example.com", "port": 587, "username": "user", "password": "pass",
                          "use_tls": True, "use_ssl": False})

    def test_smtp_port_465_by_default_with_ssl(self) -> None:
        """An empty SMTP_PORT, as in .env.example, reaches the server on port 465 over SSL, not STARTTLS."""
        variables = {"SMTP_HOST": "smtp.example.com", "DEFAULT_FROM_EMAIL": "Rental <noreply@example.com>",
                     "SMTP_PORT": ""}
        options = self.mailers(variables)["default"]["OPTIONS"]
        self.assertEqual((options["port"], options["use_ssl"], options["use_tls"]), (465, True, False))
