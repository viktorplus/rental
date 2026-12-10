"""The mails of the project: the queue that sends them and the mails of the users app.

Every mail is a row of OutboxMail first (queue_mail), written in the transaction of the change it tells about; after
the commit the mail thread sends it, and send_mails sends whatever stayed behind. A reset request is a row too, the same
for any email (queue_password_reset): the sender looks for the user and writes the mail only when it goes. This module
alone hands mails to Django's mail functions.

The users app mails the confirmation link, the notice about a taken email and the link to a new password. Such a mail
carries only a link to a page of the site; the page sends the token of the link to the API.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from django.conf import settings
from django.core.mail import send_mail
from django.db import connection, transaction
from django.db.models import QuerySet
from django.utils import timezone, translation
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

from apps.common.demo.people import is_demo_email
from apps.users.constants import (
    EMAIL_CONFIRMATION,
    EMAIL_CONFIRMATION_HOURS,
    MAIL_ATTEMPTS,
    PASSWORD_RESET,
    PASSWORD_RESET_MINUTES,
)
from apps.users.models import OutboxMail, User
from apps.users.repositories import UserRepository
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

    With SITE_DOMAIN it is https://<domain>/; without it http://<the first name of ALLOWED_HOSTS>:<WEB_PORT>/ (the
    address of the server, the port left out when it is 80). A pattern names no address: "*" is skipped, ".domain"
    (the domain and its subdomains) gives the domain. No name left is what Django lets a computer with DEBUG answer
    as localhost.
    """
    if settings.SITE_DOMAIN:
        return f"https://{settings.SITE_DOMAIN}/"
    host = next((name.removeprefix(".") for name in settings.ALLOWED_HOSTS if name != "*"), "localhost")
    port = "" if settings.WEB_PORT == 80 else f":{settings.WEB_PORT}"
    return f"http://{host}{port}/"


def queue_mail(to: str, subject: str, body: str) -> None:
    """Write the mail into the queue in the current transaction; after the commit the mail thread sends it.

    A rolled back transaction leaves no mail. If the process stops before the mail is sent, send_mails sends it.
    """
    _queue(OutboxMail(to=to, subject=subject, body=body))


def queue_password_reset(email: str) -> None:
    """Queue a request for the link to a new password: one row, the same for any email; the sender settles it.

    The request does the same work whoever has the email, so neither its answer nor its time tells who exists. The
    sender mails the link if an active user has the email, confirmed or not, and deletes the row otherwise.
    """
    _queue(OutboxMail(to=email, subject="", is_reset_request=True))


def _queue(mail: OutboxMail) -> None:
    """Write the row in the current transaction and hand it to the mail thread after the commit."""
    mail.save()
    # robust: a mail thread that cannot take the mail (the process is stopping) is logged; send_mails sends it later.
    transaction.on_commit(lambda: MAILER.submit(_deliver, mail.pk), robust=True)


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
            outcome = _send(mail)
            if outcome:
                sent += 1
            elif outcome is False:
                failed += 1
    return sent, failed


def _waiting() -> QuerySet[OutboxMail]:
    """The mails not sent yet that still have attempts left."""
    return OutboxMail.objects.filter(sent_at__isnull=True, attempts__lt=MAIL_ATTEMPTS)


def _deliver(pk: UUID) -> None:
    """Send one queued mail; runs in the mail thread, after the answer, so a failure is only logged."""
    try:
        with transaction.atomic():
            # The row stays locked while the mail goes: send_mails skips it instead of sending it a second time.
            mail = _waiting().filter(pk=pk).select_for_update(skip_locked=True).first()
            if mail is not None:
                _send(mail)
    except Exception:
        # The database is out of reach: the mail waits in the queue for send_mails.
        logger.exception("The mail %s was not sent", pk)
    finally:
        # The thread lives as long as the process: a connection kept between mails would go stale.
        connection.close()


def _send(mail: OutboxMail) -> bool | None:
    """Hand the mail to the mail server and write the outcome into its row; a failure is logged, not raised.

    True: sent; False: refused, waits for the next run. A reset request becomes the mail with the link first; with no
    active user to mail it is deleted, a mail to a demo address too (is_demo_email()), and None tells that there was
    nothing to send.
    """
    if mail.is_reset_request:
        user = UserRepository().find_by_email(mail.to)
        if user is None or not user.is_active:
            mail.delete()
            return None
        # Made for this attempt only: a refused mail keeps no token, the next run makes a new one.
        mail.to = user.email
        mail.subject, mail.body = _link_mail(user, RESET_SUBJECT, RESET_BODY, NEW_PASSWORD_PAGE, PASSWORD_RESET)
    if is_demo_email(mail.to):
        # No mailbox stands behind a demo address: the mail would only come back refused to the sender.
        logger.info("The mail to the demo address %s is not sent: %s", mail.to, mail.subject)
        mail.delete()
        return None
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
    mail.save(update_fields=["to", "subject", "attempts", "sent_at", "body"])
    return True


def _link_mail(user: User, subject: Promise, body: Promise, page: str, purpose: str) -> tuple[str, str]:
    """The subject and the body of a mail to the user with a link to the page of the site and a token of the purpose.

    The token carries the account as it is when the token is made: a later change of the password, the confirmation or
    a login makes the link invalid.
    """
    # The language of the site, as the booking mails. Not a decorator: it would share one language between threads.
    with translation.override(settings.LANGUAGE_CODE):
        link = f"{site_url()}#/{page}?token={make_token(user, purpose)}"
        values = {"link": link, "hours": EMAIL_CONFIRMATION_HOURS, "minutes": PASSWORD_RESET_MINUTES}
        return str(subject), body % values


def _queue_link(user: User, subject: Promise, body: Promise, page: str, purpose: str) -> None:
    """Queue a mail to the user with a link; called inside the transaction of the change it tells about."""
    queue_mail(user.email, *_link_mail(user, subject, body, page, purpose))


def send_confirmation(user: User) -> None:
    """Mail a new user the link that confirms the email."""
    _queue_link(user, CONFIRMATION_SUBJECT, CONFIRMATION_BODY, CONFIRM_PAGE, EMAIL_CONFIRMATION)


def send_taken_email_notice(user: User) -> None:
    """Tell the owner of a confirmed email that someone registered with it; the link sets a new password."""
    _queue_link(user, TAKEN_EMAIL_SUBJECT, TAKEN_EMAIL_BODY, NEW_PASSWORD_PAGE, PASSWORD_RESET)
