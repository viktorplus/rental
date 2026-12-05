"""Mails of the users app: the confirmation link, the notice about a taken email and the link to a new password.

A mail carries only a link to a page of the site; the page sends the token of the link to the API.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.mail import send_mail
from django.utils import translation
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

from apps.users.constants import EMAIL_CONFIRMATION, EMAIL_CONFIRMATION_HOURS, PASSWORD_RESET, PASSWORD_RESET_MINUTES
from apps.users.models import User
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


def _send(user: User, subject: Promise, body: Promise, page: str, purpose: str, site_url: str) -> None:
    """Hand the mail to the mail thread and return at once; called after the commit."""
    MAILER.submit(_deliver, user, subject, body, page, purpose, site_url)


def _deliver(user: User, subject: Promise, body: Promise, page: str, purpose: str, site_url: str) -> None:
    """Mail the user a link to the page of the site with a token of the purpose; a failure is only logged.

    Runs in the mail thread, after the answer: nobody is there to receive an exception, the log keeps it.
    """
    try:
        # The language of the site, as the booking mails. Not a decorator: it would share one language between threads.
        with translation.override(settings.LANGUAGE_CODE):
            link = f"{site_url}#/{page}?token={make_token(user, purpose)}"
            values = {"link": link, "hours": EMAIL_CONFIRMATION_HOURS, "minutes": PASSWORD_RESET_MINUTES}
            send_mail(str(subject), body % values, None, [user.email])
    except Exception:
        # A refused connection, a timeout, an SMTP error answer: all end here.
        logger.exception("User %s: the %s mail was not sent", user.pk, page)


def send_confirmation(user: User, site_url: str) -> None:
    """Mail a new user the link that confirms the email."""
    _send(user, CONFIRMATION_SUBJECT, CONFIRMATION_BODY, CONFIRM_PAGE, EMAIL_CONFIRMATION, site_url)


def send_taken_email_notice(user: User, site_url: str) -> None:
    """Tell the owner of a confirmed email that someone registered with it; the link sets a new password."""
    _send(user, TAKEN_EMAIL_SUBJECT, TAKEN_EMAIL_BODY, NEW_PASSWORD_PAGE, PASSWORD_RESET, site_url)


def send_password_reset(user: User, site_url: str) -> None:
    """Mail the link that sets a new password."""
    _send(user, RESET_SUBJECT, RESET_BODY, NEW_PASSWORD_PAGE, PASSWORD_RESET, site_url)
