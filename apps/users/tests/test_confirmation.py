"""Tests of the email confirmation and the password reset through HTTP: the mails, their links and the tokens."""

import importlib
import os
import re
import time
from io import StringIO
from typing import Any
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import translation

import config.settings
from apps.common.tests.factories import create_user
from apps.users.constants import (
    EMAIL_CONFIRMATION_HOURS,
    LANDLORD_GROUP,
    PASSWORD_RESET_MINUTES,
    SEND_MAILS_LIMIT,
    TENANT_GROUP,
)
from apps.users.models import OutboxMail, User
from apps.users.services.mails import MAILER, send_pending, site_url
from apps.users.tests.test_auth_api import PASSWORD, AuthApiTestCase, limit

NEW_PASSWORD = "Qw7!otherStrong-pass"
# The only thing a mail of this app carries for the person: a link to a page of the site with the token.
LINK = re.compile(r"(?P<site>https?://\S+/)#/(?P<page>confirm-email|new-password)\?token=(?P<token>\S+)")
INVALID_TOKEN = {"detail": "The link is invalid or has expired.", "code": "invalid_token"}


def wait_for_mails() -> None:
    """Wait until the mail thread has sent every mail handed to it so far: it takes them one by one, in order."""
    MAILER.submit(int).result()


def deliver_mails() -> None:
    """Send the queued mails in this thread, as the mail thread does after a commit.

    A test of TestCase never commits: the mail thread, with its own connection, would not see the queued rows.
    """
    send_pending(SEND_MAILS_LIMIT)


def send_mails() -> str:
    """Run python manage.py send_mails and return what it printed."""
    out = StringIO()
    call_command("send_mails", stdout=out)
    return out.getvalue().strip()


# The links of the tests lead to the host of the test client: no domain, it is the first allowed host, port 80.
@override_settings(SITE_DOMAIN="", ALLOWED_HOSTS=["testserver"], WEB_PORT=80)
class MailLinkTestCase(AuthApiTestCase):
    """Registration, the reset request and the pages of the links, each mail sent as after a commit."""

    DATA = {"first_name": "Anna", "last_name": "Berg", "email": "anna@example.com", "password": PASSWORD,
            "password2": PASSWORD}

    def setUp(self) -> None:
        """The mail thread gets nothing: the tests send the queue themselves with deliver_mails()."""
        super().setUp()
        self.enterContext(mock.patch("apps.users.services.mails.MAILER"))

    def register(self, **data: Any) -> Any:
        """Register with the default data and these changes; the mails of the commit are sent."""
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/api/v1/auth/register/", {**self.DATA, **data}, format="json")
        deliver_mails()
        return response

    def request_reset(self, email: str) -> Any:
        """Ask for a new password for this email; the mails of the commit are sent."""
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/api/v1/auth/password-reset/", {"email": email}, format="json")
        deliver_mails()
        return response

    def confirm(self, token: str, password: str = PASSWORD) -> Any:
        """Send the token of a confirmation link with the password of the registration."""
        return self.client.post("/api/v1/auth/confirm-email/", {"token": token, "password": password}, format="json")

    def reset(self, token: str, password: str = NEW_PASSWORD, password2: str | None = None) -> Any:
        """Send the token of a reset link with the new password twice."""
        return self.client.post("/api/v1/auth/password-reset/confirm/", {
            "token": token, "password": password, "password2": password if password2 is None else password2,
        }, format="json")

    def link(self, message: mail.EmailMessage, page: str, site: str = "http://testserver/") -> str:
        """Return the token of the only link in the mail; the link leads to this page of the site."""
        links = LINK.findall(message.body)
        self.assertEqual([(found_site, found) for found_site, found, _ in links], [(site, page)])
        return links[0][2]


class SiteAddressTests(MailLinkTestCase):
    """The links of the mails lead to the site of the settings, whatever Host the request names."""

    def mails_through_host(self, host: str) -> list[mail.EmailMessage]:
        """Register a new and a taken email and ask for a new password, all with this Host; return the mails."""
        create_user("taken@example.com")
        for url, body in (("/api/v1/auth/register/", self.DATA),
                          ("/api/v1/auth/register/", {**self.DATA, "email": "taken@example.com"}),
                          ("/api/v1/auth/password-reset/", {"email": "anna@example.com"})):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.post(url, body, format="json", headers={"host": host}).status_code, 202)
        deliver_mails()
        self.assertEqual(len(mail.outbox), 3)
        return mail.outbox

    @override_settings(SITE_DOMAIN="rental.example.com", ALLOWED_HOSTS=["rental.example.com", "evil.example"])
    def test_links_lead_to_the_domain_of_the_site(self) -> None:
        """SITE_DOMAIN set, the request came with Host evil.example: every link is https://rental.example.com/."""
        for message, page in zip(self.mails_through_host("evil.example"),
                                 ("confirm-email", "new-password", "new-password"), strict=True):
            self.link(message, page, "https://rental.example.com/")

    @override_settings(SITE_DOMAIN="", ALLOWED_HOSTS=["127.0.0.1", "localhost", "evil.example"], WEB_PORT=8000)
    def test_without_a_domain_links_lead_to_the_first_allowed_host(self) -> None:
        """No SITE_DOMAIN: http, the first name of ALLOWED_HOSTS and WEB_PORT (left out when 80), never the Host.

        With the values of .env.example the links lead to http://127.0.0.1:8000/. A pattern is no address: "*" is
        skipped, ".rental.example" (the domain and its subdomains) leads to the domain itself.
        """
        for message, page in zip(self.mails_through_host("evil.example"),
                                 ("confirm-email", "new-password", "new-password"), strict=True):
            self.link(message, page, "http://127.0.0.1:8000/")
        for hosts, port, site in ((["203.0.113.5", "localhost"], 80, "http://203.0.113.5/"),
                                  (["*", "203.0.113.5"], 80, "http://203.0.113.5/"),
                                  ([".rental.example", "evil.example"], 8001, "http://rental.example:8001/"),
                                  (["*"], 8000, "http://localhost:8000/")):
            with self.subTest(hosts=hosts, port=port), override_settings(ALLOWED_HOSTS=hosts, WEB_PORT=port):
                self.assertEqual(site_url(), site)


class ConfirmEmailTests(MailLinkTestCase):
    """auth/confirm-email/: a new user logs in only after the link of the mail; a token works once and not forever."""

    def test_new_user_logs_in_only_after_the_link(self) -> None:
        """202, the mail with the link; login before the link is the 401 of a wrong password, after it 200."""
        self.assertEqual(self.register().status_code, 202)
        self.assertIsNone(User.objects.get().email_verified_at)
        self.assertEqual([message.to for message in mail.outbox], [["anna@example.com"]])
        token = self.link(mail.outbox[0], "confirm-email")
        before = self.login("anna@example.com")
        wrong = self.login("anna@example.com", "Wrong!pass-2026")
        self.assertEqual((before.status_code, before.json()), (401, wrong.json()))
        self.assertEqual(before.json()["code"], "no_active_account")
        response = self.confirm(token)
        self.assertEqual((response.status_code, set(response.json())), (200, {"detail"}))
        self.assertIsNotNone(User.objects.get().email_verified_at)
        self.assertEqual(self.login("anna@example.com").status_code, 200)

    def test_used_broken_foreign_and_expired_tokens_get_one_400(self) -> None:
        """A token used once, broken, made for a reset or past EMAIL_CONFIRMATION_HOURS: the same 400 invalid_token."""
        self.register()
        token = self.link(mail.outbox[0], "confirm-email")
        later = time.time() + EMAIL_CONFIRMATION_HOURS * 3600 + 1
        with mock.patch("django.core.signing.time.time", return_value=later):
            expired = self.confirm(token)
        self.request_reset("anna@example.com")
        foreign = self.confirm(self.link(mail.outbox[1], "new-password"))
        self.assertEqual(self.confirm(token).status_code, 200)
        for name, response in (("expired", expired), ("used", self.confirm(token)), ("foreign", foreign),
                               ("broken", self.confirm(token[:-2])), ("empty", self.confirm("x"))):
            with self.subTest(token=name):
                self.assertEqual((response.status_code, response.json()), (400, INVALID_TOKEN))

    def test_wrong_password_gets_the_400_of_a_bad_token(self) -> None:
        """The link with another password than the one of the registration: 400 invalid_token, the email waits."""
        self.register()
        token = self.link(mail.outbox[0], "confirm-email")
        response = self.confirm(token, NEW_PASSWORD)
        self.assertEqual((response.status_code, response.json()), (400, INVALID_TOKEN))
        self.assertIsNone(User.objects.get().email_verified_at)
        self.assertEqual(self.confirm(token).status_code, 200)

    def test_no_mail_before_the_commit(self) -> None:
        """The mail waits for the commit: a rolled back registration sends nothing."""
        with self.captureOnCommitCallbacks() as callbacks:
            self.client.post("/api/v1/auth/register/", self.DATA, format="json")
        self.assertEqual((len(mail.outbox), len(callbacks)), (0, 1))

    def test_inactive_and_unverified_users_get_the_401_of_a_wrong_password(self) -> None:
        """A verified user turned off and a user without confirmation: the same 401 as an unknown email."""
        create_user("off@example.com", password=PASSWORD, is_active=False)
        create_user("new@example.com", password=PASSWORD, email_verified_at=None)
        unknown = self.login("nobody@example.com").json()
        for email in ("off@example.com", "new@example.com"):
            with self.subTest(email=email):
                response = self.login(email)
                self.assertEqual((response.status_code, response.json()), (401, unknown))

    def test_over_the_limit_gets_429(self) -> None:
        """One attempt more than the "confirm_email" rate allows in a minute gets 429 throttled."""
        for _ in range(limit("confirm_email")):
            self.assertEqual(self.confirm("x").status_code, 400)
        response = self.confirm("x")
        self.assertEqual((response.status_code, response.json()["code"]), (429, "throttled"))


class RegisterAgainTests(MailLinkTestCase):
    """auth/register/ on a taken email: the same 202; who gets what mail and whose data changes."""

    def test_unverified_email_takes_the_data_of_the_new_registration(self) -> None:
        """One row with the names, password and role of the second registration; only the new link works."""
        self.register(is_landlord=True)
        accepted = self.register(first_name="Lena", last_name="Wolf", password=NEW_PASSWORD, password2=NEW_PASSWORD)
        self.assertEqual(accepted.json(), self.register(email="free@example.com").json())
        user = User.objects.get(email="anna@example.com")
        self.assertEqual((user.first_name, user.last_name, user.check_password(NEW_PASSWORD)), ("Lena", "Wolf", True))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), [TENANT_GROUP])
        first, second = (self.link(message, "confirm-email") for message in mail.outbox[:2])
        self.assertEqual(self.confirm(first).json(), INVALID_TOKEN)
        self.assertEqual(self.confirm(second, NEW_PASSWORD).status_code, 200)

    def test_last_registration_of_a_stranger_does_not_get_into_the_account_of_the_owner(self) -> None:
        """A stranger registers the owner's email before and after the owner: the stranger never gets in.

        The latest link in the owner's mailbox carries the stranger's password: the owner's password does not open it.
        """
        stranger = {"password": "Str4nger!pass-2026", "password2": "Str4nger!pass-2026"}
        self.register(**stranger)
        self.register()
        self.register(**stranger)
        latest = self.link(mail.outbox[-1], "confirm-email")
        self.assertEqual(self.confirm(latest).json(), INVALID_TOKEN)
        self.register()
        self.assertEqual(self.confirm(self.link(mail.outbox[-1], "confirm-email")).status_code, 200)
        self.assertEqual(self.login("anna@example.com", stranger["password"]).status_code, 401)
        self.assertEqual(self.login("anna@example.com").status_code, 200)

    def test_verified_email_changes_nothing_and_the_owner_gets_a_reset_link(self) -> None:
        """The owner keeps the data and the password and gets a mail with the link to a new password."""
        owner = create_user("anna@example.com", TENANT_GROUP, first_name="Erste", password="Old!pass-2026")
        self.assertEqual(self.register(is_landlord=True).status_code, 202)
        owner.refresh_from_db()
        self.assertEqual((owner.first_name, owner.check_password("Old!pass-2026")), ("Erste", True))
        self.assertEqual(list(owner.groups.values_list("name", flat=True)), [TENANT_GROUP])
        self.assertEqual([message.to for message in mail.outbox], [["anna@example.com"]])
        self.assertEqual(self.reset(self.link(mail.outbox[0], "new-password")).status_code, 200)

    def test_turned_off_and_unverified_staff_get_no_mail_and_keep_their_data(self) -> None:
        """A user turned off (verified or not) and a superuser without confirmation: no mail, nothing changes."""
        create_user("off@example.com", is_active=False, first_name="Off")
        create_user("new-off@example.com", is_active=False, email_verified_at=None, first_name="Off")
        User.objects.create_superuser("root@example.com", "Old!pass-2026", first_name="Off", last_name="Root",
                                      email_verified_at=None)
        free = self.register(email="free@example.com").json()
        mail.outbox.clear()
        for email in ("off@example.com", "new-off@example.com", "root@example.com"):
            with self.subTest(email=email):
                self.assertEqual(self.register(email=email).json(), free)
                self.assertEqual(User.objects.get(email=email).first_name, "Off")
        self.assertEqual(mail.outbox, [])


    def test_second_registration_adds_the_landlord_role(self) -> None:
        """A tenant registration, then one with is_landlord: the unverified user is in both groups."""
        self.register()
        self.register(is_landlord=True)
        self.assertCountEqual(User.objects.get().groups.values_list("name", flat=True), [TENANT_GROUP, LANDLORD_GROUP])


class PasswordResetTests(MailLinkTestCase):
    """auth/password-reset/ and auth/password-reset/confirm/: one answer for any email, a link that works once."""

    @classmethod
    def setUpTestData(cls) -> None:
        """A verified user, one without confirmation and one turned off."""
        cls.user = create_user("anna@example.com", TENANT_GROUP, password=PASSWORD)
        create_user("new@example.com", password=PASSWORD, email_verified_at=None)
        create_user("off@example.com", password=PASSWORD, is_active=False)

    def test_any_email_gets_the_same_202_and_only_an_active_user_a_mail(self) -> None:
        """Free, unverified, verified and turned off: one answer; the mail goes to the two active users only."""
        answers = [self.request_reset(email) for email in
                   ("free@example.com", "new@example.com", "Anna@Example.com", "off@example.com")]
        self.assertEqual({(answer.status_code, answer.content) for answer in answers},
                         {(202, answers[0].content)})
        self.assertEqual([message.to for message in mail.outbox], [["new@example.com"], ["anna@example.com"]])

    def test_request_does_the_same_database_work_for_any_email(self) -> None:
        """Free, unverified, verified and turned off: as many queries in the request for each; its time tells nothing.

        Each request writes the same row of the queue; the sender looks for the user, after the answer.
        """
        counts = []
        for email in ("free@example.com", "new@example.com", "anna@example.com", "off@example.com"):
            with CaptureQueriesContext(connection) as queries, self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.post("/api/v1/auth/password-reset/", {"email": email},
                                                  format="json").status_code, 202)
            counts.append(len(queries))
        self.assertEqual(len(set(counts)), 1, counts)

    def test_request_is_in_the_queue_at_once_and_send_mails_sends_it(self) -> None:
        """A process killed right after the 202 loses no mail: the row of the request is there, send_mails sends it.

        Every email gets its row, without a body: the token is made only when the mail goes, and a refused mail keeps
        none. The row of an email without an active user goes away without a mail.
        """
        for email in ("Anna@Example.com", "free@example.com", "off@example.com"):
            # No commit callbacks run: the mail thread gets nothing, as in a process killed after the answer.
            self.client.post("/api/v1/auth/password-reset/", {"email": email}, format="json")
        self.assertEqual(list(OutboxMail.objects.values_list("body", "sent_at")), [("", None)] * 3)
        with (mock.patch("apps.users.services.mails.send_mail", side_effect=OSError("refused")),
              self.assertLogs("apps", "ERROR")):
            self.assertEqual(send_mails(), "Sent: 0. Failed: 1.")
        self.assertEqual(list(OutboxMail.objects.values_list("body", "sent_at", "attempts")), [("", None, 1)])
        self.assertEqual((send_mails(), mail.outbox[0].to), ("Sent: 1. Failed: 0.", ["anna@example.com"]))
        self.assertEqual(self.reset(self.link(mail.outbox[0], "new-password")).status_code, 200)
        self.assertEqual(list(OutboxMail.objects.values_list("body", flat=True)), [""])

    def test_new_password_works_and_old_password_and_refresh_do_not(self) -> None:
        """The new password logs in, the old one is 401, the refresh token from before is 401."""
        refresh = self.login("anna@example.com").json()["refresh"]
        self.request_reset("anna@example.com")
        response = self.reset(self.link(mail.outbox[0], "new-password"))
        self.assertEqual((response.status_code, set(response.json())), (200, {"detail"}))
        self.assertEqual(self.login("anna@example.com", NEW_PASSWORD).status_code, 200)
        self.assertEqual(self.login("anna@example.com").status_code, 401)
        again = self.client.post("/api/v1/auth/refresh/", {"refresh": refresh}, format="json")
        self.assertEqual((again.status_code, again.json()["code"]), (401, "token_not_valid"))

    def test_reset_confirms_the_email(self) -> None:
        """The link reached the mailbox: a user without confirmation logs in with the new password."""
        self.request_reset("new@example.com")
        self.reset(self.link(mail.outbox[0], "new-password"))
        self.assertEqual(self.login("new@example.com", NEW_PASSWORD).status_code, 200)

    def test_reset_of_an_unconfirmed_account_drops_the_data_of_its_registration(self) -> None:
        """A stranger registered the owner's email as a landlord: the owner's reset leaves no name and no landlord role.

        The link proves only the mailbox: whatever the last registration put into the account is not the owner's.
        """
        self.register(first_name="Eve", last_name="Stranger", email="owner@example.com", is_landlord=True)
        self.request_reset("owner@example.com")
        self.assertEqual(self.reset(self.link(mail.outbox[-1], "new-password")).status_code, 200)
        user = User.objects.get(email="owner@example.com")
        self.assertEqual((user.first_name, user.last_name), ("", ""))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), [TENANT_GROUP])

    def test_reset_of_a_confirmed_account_keeps_its_data(self) -> None:
        """A confirmed landlord sets a new password: the names and both roles stay."""
        create_user("lena@example.com", TENANT_GROUP, LANDLORD_GROUP, first_name="Lena", last_name="Wolf")
        self.request_reset("lena@example.com")
        self.reset(self.link(mail.outbox[0], "new-password"))
        user = User.objects.get(email="lena@example.com")
        self.assertEqual((user.first_name, user.last_name), ("Lena", "Wolf"))
        self.assertCountEqual(user.groups.values_list("name", flat=True), [TENANT_GROUP, LANDLORD_GROUP])

    def test_passwords_are_checked_as_at_registration(self) -> None:
        """Different passwords: 400 on password2; a weak one: 400 on password; the token still works after both."""
        self.request_reset("anna@example.com")
        token = self.link(mail.outbox[0], "new-password")
        different = self.reset(token, password2="Other!pass-2026")
        weak = self.reset(token, password="12345678")
        self.assertEqual((different.status_code, list(different.json()["fields"])), (400, ["password2"]))
        self.assertEqual((weak.status_code, list(weak.json()["fields"])), (400, ["password"]))
        self.assertEqual(self.reset(token).status_code, 200)

    def test_used_and_expired_tokens_get_one_400(self) -> None:
        """A used token and one past PASSWORD_RESET_MINUTES: the same 400 invalid_token, the password stays."""
        self.request_reset("anna@example.com")
        self.request_reset("new@example.com")
        used, late = (self.link(message, "new-password") for message in mail.outbox)
        self.reset(used)
        later = time.time() + PASSWORD_RESET_MINUTES * 60 + 1
        with mock.patch("django.core.signing.time.time", return_value=later):
            expired = self.reset(late, password="Third!pass-2026")
        for name, response in (("used", self.reset(used, password="Third!pass-2026")), ("expired", expired)):
            with self.subTest(token=name):
                self.assertEqual((response.status_code, response.json()), (400, INVALID_TOKEN))
        self.assertEqual(self.login("new@example.com").status_code, 401)
        self.assertTrue(User.objects.get(email="new@example.com").check_password(PASSWORD))

    def test_over_the_limit_gets_429_on_both_addresses(self) -> None:
        """The request and the new password share the "password_reset" rate: one attempt more gets 429."""
        for number in range(limit("password_reset")):
            if number % 2:
                self.request_reset("free@example.com")
            else:
                self.reset("x")
        for response in (self.request_reset("free@example.com"), self.reset("x")):
            self.assertEqual((response.status_code, response.json()["code"]), (429, "throttled"))


class MailTests(MailLinkTestCase):
    """The mails of this app: only the link, in the language of the site; a failure does not change the answer."""

    def test_mail_carries_the_token_only_inside_the_link(self) -> None:
        """The token is written once, in the link, not as a line of its own."""
        create_user("taken@example.com")
        self.register()
        self.register(email="taken@example.com")
        self.request_reset("anna@example.com")
        for message in mail.outbox:
            with self.subTest(subject=message.subject):
                token = LINK.search(message.body).group("token")
                self.assertEqual(message.body.count(token), 1)
                self.assertEqual(message.from_email, settings.DEFAULT_FROM_EMAIL)

    def test_mail_is_in_the_language_of_the_site(self) -> None:
        """A registration from a German page: the mail is in LANGUAGE_CODE, as the booking mails."""
        self.addCleanup(translation.activate, translation.get_language())
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/api/v1/auth/register/", self.DATA, format="json",
                                        headers={"accept-language": "de"})
        deliver_mails()
        self.assertEqual(response["Content-Language"], "de")
        self.assertEqual(mail.outbox[0].subject, "Confirm your email")

    def test_failing_mail_server_does_not_change_the_answer(self) -> None:
        """The mail server refuses: the registration and the reset request still get their 202, the log has it.

        Both refused mails stay in the queue for send_mails.
        """
        free = self.register(email="free@example.com")
        with (mock.patch("apps.users.services.mails.send_mail", side_effect=OSError("refused")),
              self.assertLogs("apps", "ERROR") as logs):
            registered = self.register()
            reset = self.request_reset("anna@example.com")
        self.assertEqual((registered.status_code, registered.content), (202, free.content))
        self.assertEqual(reset.status_code, 202)
        self.assertTrue(all("was not sent" in line for line in logs.output))
        self.assertEqual(sorted(OutboxMail.objects.filter(sent_at=None).values_list("to", flat=True)),
                         ["anna@example.com", "anna@example.com"])


class MailSettingsTests(TestCase):
    """DEFAULT_FROM_EMAIL from .env; an SMTP server without a sender address stops the start."""

    @staticmethod
    def sender(variables: dict[str, str]) -> str:
        """Read config/settings.py again with these environment variables and return its DEFAULT_FROM_EMAIL."""
        try:
            with mock.patch.dict(os.environ, variables):
                return importlib.reload(config.settings).DEFAULT_FROM_EMAIL
        finally:
            importlib.reload(config.settings)

    def test_sender_comes_from_env(self) -> None:
        """DEFAULT_FROM_EMAIL of .env is the sender, with or without SMTP_HOST."""
        for host in ("", "smtp.example.com"):
            with self.subTest(host=host):
                sender = self.sender({"DEFAULT_FROM_EMAIL": "Rental <mail@rental.example>", "SMTP_HOST": host})
                self.assertEqual(sender, "Rental <mail@rental.example>")

    def test_console_without_sender_uses_a_local_address(self) -> None:
        """No SMTP_HOST and no sender: the console mails come from a local address."""
        self.assertEqual(self.sender({"DEFAULT_FROM_EMAIL": "", "SMTP_HOST": ""}), "Rental <noreply@localhost>")

    def test_smtp_without_sender_stops_the_start(self) -> None:
        """SMTP_HOST set and DEFAULT_FROM_EMAIL empty: ImproperlyConfigured that names the variable."""
        with self.assertRaisesRegex(ImproperlyConfigured, "DEFAULT_FROM_EMAIL"):
            self.sender({"DEFAULT_FROM_EMAIL": "", "SMTP_HOST": "smtp.example.com"})

