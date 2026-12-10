"""Tests of the mail queue: OutboxMail rows, the background sender, the send_mails command, no direct sending."""

import ast
import threading
from io import StringIO
from pathlib import Path
from smtplib import SMTPException
from typing import Any
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.common.demo.people import DEMO_EMAIL_SUFFIX
from apps.common.tests.factories import create_user
from apps.users.constants import MAIL_ATTEMPTS
from apps.users.models import OutboxMail
from apps.users.tests.test_auth_api import FAST_PASSWORDS, PASSWORD
from apps.users.tests.test_confirmation import wait_for_mails

APPS_DIR = Path(settings.BASE_DIR) / "apps"
# The only module that hands a mail to Django's mail functions: everything else queues it.
MAIL_MODULE = APPS_DIR / "users" / "services" / "mails.py"
DIRECT_SENDERS = {"send_mail", "send_mass_mail"}
LOCMEM_SEND = "django.core.mail.backends.locmem.EmailBackend.send_messages"


class SendMailsCommandTests(TestCase):
    """python manage.py send_mails: the mails that wait are sent, a failure is counted and kept for the next run."""

    @staticmethod
    def send_mails(*args: str) -> str:
        """Run the command and return what it printed."""
        out = StringIO()
        call_command("send_mails", *args, stdout=out)
        return out.getvalue().strip()

    def test_sends_the_waiting_mails_and_keeps_a_failed_one(self) -> None:
        """One mail goes, one is refused; a sent one and one out of attempts are not touched; the next run sends it."""
        sent_before = OutboxMail.objects.create(to="old@example.com", subject="Old", body="", sent_at=timezone.now())
        given_up = OutboxMail.objects.create(to="lost@example.com", subject="Lost", body="Body",
                                             attempts=MAIL_ATTEMPTS)
        good = OutboxMail.objects.create(to="anna@example.com", subject="Hello", body="Body of the mail")
        bad = OutboxMail.objects.create(to="bad@example.com", subject="Hello", body="Body")

        def refuse_bad(backend: Any, messages: list[mail.EmailMessage]) -> int:
            if messages[0].to == ["bad@example.com"]:
                raise SMTPException("550 no such user")
            mail.outbox.extend(messages)
            return len(messages)

        with mock.patch(LOCMEM_SEND, autospec=True, side_effect=refuse_bad), self.assertLogs("apps", "ERROR"):
            self.assertEqual(self.send_mails(), "Sent: 1. Failed: 1.")
        self.assertEqual([(message.to, message.subject, message.body) for message in mail.outbox],
                         [(["anna@example.com"], "Hello", "Body of the mail")])
        for row in (good, bad, sent_before, given_up):
            row.refresh_from_db()
        # A sent mail keeps who, what and when, not its body: a body may carry a link that opens the account.
        self.assertEqual((good.sent_at is not None, good.body, good.attempts), (True, "", 1))
        self.assertEqual((bad.sent_at, bad.body, bad.attempts), (None, "Body", 1))
        self.assertIn("550 no such user", bad.last_error)
        self.assertEqual((sent_before.attempts, given_up.attempts, given_up.sent_at), (0, MAIL_ATTEMPTS, None))
        self.assertEqual(self.send_mails(), "Sent: 1. Failed: 0.")
        self.assertEqual(mail.outbox[-1].to, ["bad@example.com"])
        self.assertEqual(self.send_mails(), "Sent: 0. Failed: 0.")

    def test_limit_sends_the_oldest_first(self) -> None:
        """--limit 2 of three waiting mails: the two oldest go now, the third one with the next run."""
        for number in range(3):
            OutboxMail.objects.create(to=f"user{number}@example.com", subject="Hello", body="Body")
        self.assertEqual(self.send_mails("--limit", "2"), "Sent: 2. Failed: 0.")
        self.assertEqual([message.to for message in mail.outbox], [["user0@example.com"], ["user1@example.com"]])
        self.assertEqual(self.send_mails(), "Sent: 1. Failed: 0.")

    def test_demo_address_gets_no_mail(self) -> None:
        """A mail and a reset request to a demo address are dropped, not sent; a real address next to them is."""
        create_user(email=f"T1{DEMO_EMAIL_SUFFIX.upper()}", password=PASSWORD)
        OutboxMail.objects.create(to=f"l1{DEMO_EMAIL_SUFFIX}", subject="Booking", body="Body")
        OutboxMail.objects.create(to=f"t1{DEMO_EMAIL_SUFFIX}", subject="", is_reset_request=True)
        OutboxMail.objects.create(to="anna@example.com", subject="Hello", body="Body")
        with self.assertLogs("apps.users.services.mails", "INFO") as logs:
            self.assertEqual(self.send_mails(), "Sent: 1. Failed: 0.")
        self.assertEqual([message.to for message in mail.outbox], [["anna@example.com"]])
        self.assertEqual(list(OutboxMail.objects.values_list("to", flat=True)), ["anna@example.com"])
        self.assertEqual(sum("demo address" in line for line in logs.output), 2)


@FAST_PASSWORDS
@override_settings(SITE_DOMAIN="", ALLOWED_HOSTS=["testserver"])
class BackgroundSenderTests(TransactionTestCase):
    """A registration commits its mail to the queue; the mail thread sends it after the answer and marks it sent."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def setUp(self) -> None:
        """Clear the cache: the registration limit keeps its counters there."""
        cache.clear()

    def test_answer_comes_before_the_mail_and_the_mail_is_marked_sent(self) -> None:
        """The mail server is slow: each 202 comes first, the mail waits in the queue, then goes from another thread.

        A registration and a reset request alike.
        """
        create_user("taken@example.com", password=PASSWORD)
        data = {"first_name": "Anna", "last_name": "Berg", "email": "anna@example.com", "password": PASSWORD,
                "password2": PASSWORD}
        senders = []
        for url, body, to in (("/api/v1/auth/register/", data, "anna@example.com"),
                              ("/api/v1/auth/password-reset/", {"email": "taken@example.com"}, "taken@example.com")):
            release = threading.Event()

            def slow_send(backend: Any, messages: list[mail.EmailMessage], release: threading.Event = release) -> int:
                """Hold the mail until the test lets it go; the timeout only keeps a broken test from hanging."""
                senders.append(threading.current_thread())
                release.wait(timeout=10)
                mail.outbox.extend(messages)
                return len(messages)

            with self.subTest(url=url), mock.patch(LOCMEM_SEND, autospec=True, side_effect=slow_send):
                mail.outbox.clear()
                response = self.client.post(url, body, content_type="application/json")
                self.assertEqual((response.status_code, mail.outbox), (202, []))
                self.assertEqual(OutboxMail.objects.get(sent_at=None).to, to)
                release.set()
                wait_for_mails()
                self.assertEqual([message.to for message in mail.outbox], [[to]])
        self.assertNotIn(threading.current_thread(), senders)
        self.assertFalse(OutboxMail.objects.filter(sent_at=None).exists())


class DirectSendingGuardTests(TestCase):
    """Every mail goes through the queue: no code of apps/ calls Django's mail functions but the mail module."""

    def test_only_the_mail_module_sends_mails(self) -> None:
        """No call of send_mail or send_mass_mail in apps/ outside apps/users/services/mails.py."""
        calls = [
            f"{path.relative_to(APPS_DIR)}:{node.lineno}"
            for path in sorted(APPS_DIR.rglob("*.py")) if path != MAIL_MODULE
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", getattr(node.func, "attr", None)) in DIRECT_SENDERS
        ]
        self.assertEqual(calls, [])
