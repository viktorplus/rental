"""The mails of the project: the queue that sends them and the mails of the users app.

Every mail is a row of OutboxMail first (queue_mail), written in the transaction of the change it tells about; after
the commit the mail thread sends it, and send_mails sends whatever stayed behind. A request whose work must not tell
who exists (the reset request) hands the mail thread the lookup of the user too (in_mail_thread). This module alone
hands mails to Django's mail functions.

The users app mails the confirmation link, the notice about a taken email and the link to a new password. Such a mail
carries only a link to a page of the site; the page sends the token of the link to the API.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from uuid import UUID

from django.conf import settings
from django.core.mail import send_mail
from django.db import connection, transaction
from django.db.models import QuerySet
from django.utils import timezone, translation
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

from apps.users.constants import (
    EMAIL_CONFIRMATION,
    EMAIL_CONFIRMATION_HOURS,
    MAIL_ATTEMPTS,
    PASSWORD_RESET,
    PASSWORD_RESET_MINUTES,
)
from apps.users.models import OutboxMail, User
from apps.users.tokens import make_token

logger = logging.getLogger(__name__)

# One worker thread sends the mails, off the request: the answer never waits for the mail server, so its time does not
# tell whether a mail went (and so whether someone has the email). One thread, not one per mail: a burst of requests
# queues mails instead of starting threads.
MAILER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="users-mail")

# The pages of the client (HashRouter) that read the token of the link.
CONFIRM_PAGE = "confirm-email"
NEW_PASSWORD_PAGE = "new-password"

CONFIRMATION_SUBJECT = _("Confirm your email")
CONFIRMATION_BODY = _("Open the link to confirm your email:\n%(link)s\n\nThe link works once, for %(hours)d hours. "
                      "If you did not register, ignore this mail.\n")
TAKEN_EMAIL_SUBJECT = _("Registration with your email")
TAKEN_EMAIL_BODY = _("Someone tried to register with your email; your account stays as it was. If it was you and you "
                     "forgot the password, set a new one by the link:\n%(link)s\n\nThe link works once, for "
                     "%(minutes)d minutes. Otherwise ignore this mail.\n")
RESET_SUBJECT = _("New password")
RESET_BODY = _("Open the link to set a new password:\n%(link)s\n\nThe link works once, for %(minutes)d minutes. If "
               "you did not ask for it, ignore this mail: the password stays as it was.\n")


def site_url() -> str:
    """The root of the site the mail links lead to, from the settings, never from the Host of a request.

    With SITE_DOMAIN it is https://<domain>/; without it http://<the first name of ALLOWED_HOSTS>/ (the address of
    the server). An empty ALLOWED_HOSTS is what Django lets a computer with DEBUG answer as localhost.
    """
    if settings.SITE_DOMAIN:
        return f"https://{settings.SITE_DOMAIN}/"
    return f"http://{(settings.ALLOWED_HOSTS or ['localhost'])[0]}/"


def queue_mail(to: str, subject: str, body: str) -> None:
    """Write the mail into the queue in the current transaction; after the commit the mail thread sends it.

    A rolled back transaction leaves no mail. If the process stops before the mail is sent, send_mails sends it.
    """
    mail = OutboxMail.objects.create(to=to, subject=subject, body=body)
    in_mail_thread(partial(_deliver, mail.pk))


def in_mail_thread(job: Callable[[], None]) -> None:
    """Run the job in the mail thread, off the request, after the commit of the current transaction.

    Outside a transaction the job is handed over at once. It runs after the answer: its failure is only logged.
    """
    # robust: a mail thread that cannot take the job (the process is stopping) is logged; a queued mail waits for
    # send_mails.
    transaction.on_commit(lambda: MAILER.submit(_run, job), robust=True)


def send_pending(limit: int) -> tuple[int, int]:
    """Send up to limit mails that wait in the queue, the oldest first; return how many were sent and how many failed.

    Each mail is taken under the lock of its row and sent in its own transaction: a mail the mail thread or another
    run is sending now is skipped, and one sent before a crash stays sent.
    """
    sent = failed = 0
    tried: list[UUID] = []
    for _attempt in range(limit):
        with transaction.atomic():
            mail = _waiting().exclude(pk__in=tried).select_for_update(skip_locked=True).first()
            if mail is None:
                break
            tried.append(mail.pk)
            if _send(mail):
                sent += 1
            else:
                failed += 1
    return sent, failed


def _waiting() -> QuerySet[OutboxMail]:
    """The mails not sent yet that still have attempts left."""
    return OutboxMail.objects.filter(sent_at__isnull=True, attempts__lt=MAIL_ATTEMPTS)


def _run(job: Callable[[], None]) -> None:
    """Do one job of the mail thread; the answer has gone, so a failure is only logged."""
    try:
        job()
    except Exception:
        # The database is out of reach: a queued mail waits for send_mails.
        logger.exception("The mail work %s failed", job)
    finally:
        # The thread lives as long as the process: a connection kept between jobs would go stale.
        connection.close()


def _deliver(pk: UUID) -> None:
    """Send one queued mail; runs in the mail thread."""
    with transaction.atomic():
        # The row stays locked while the mail goes: send_mails skips it instead of sending it a second time.
        mail = _waiting().filter(pk=pk).select_for_update(skip_locked=True).first()
        if mail is not None:
            _send(mail)


def _send(mail: OutboxMail) -> bool:
    """Hand the mail to the mail server and write the outcome into its row; a failure is logged, not raised."""
    mail.attempts += 1
    try:
        send_mail(mail.subject, mail.body, None, [mail.to])
    except Exception as exc:
        # A refused connection, a timeout, an SMTP error answer: all end here, the mail waits for the next run.
        mail.last_error = f"{type(exc).__name__}: {exc}"
        mail.save(update_fields=["attempts", "last_error"])
        logger.exception("The mail %s was not sent", mail.pk)
        return False
    mail.sent_at, mail.body = timezone.now(), ""
    mail.save(update_fields=["attempts", "sent_at", "body"])
    return True


def _queue_link(user: User, subject: Promise, body: Promise, page: str, purpose: str) -> None:
    """Queue a mail to the user with a link to the page of the site and a token of the purpose.

    Called inside the transaction of the change: the token carries the account as it is committed.
    """
    # The language of the site, as the booking mails. Not a decorator: it would share one language between threads.
    with translation.override(settings.LANGUAGE_CODE):
        link = f"{site_url()}#/{page}?token={make_token(user, purpose)}"
        values = {"link": link, "hours": EMAIL_CONFIRMATION_HOURS, "minutes": PASSWORD_RESET_MINUTES}
        queue_mail(user.email, str(subject), body % values)


def send_confirmation(user: User) -> None:
    """Mail a new user the link that confirms the email."""
    _queue_link(user, CONFIRMATION_SUBJECT, CONFIRMATION_BODY, CONFIRM_PAGE, EMAIL_CONFIRMATION)


def send_taken_email_notice(user: User) -> None:
    """Tell the owner of a confirmed email that someone registered with it; the link sets a new password."""
    _queue_link(user, TAKEN_EMAIL_SUBJECT, TAKEN_EMAIL_BODY, NEW_PASSWORD_PAGE, PASSWORD_RESET)


def send_password_reset(user: User) -> None:
    """Mail the link that sets a new password."""
    _queue_link(user, RESET_SUBJECT, RESET_BODY, NEW_PASSWORD_PAGE, PASSWORD_RESET)
