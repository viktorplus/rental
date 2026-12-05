"""Tokens of the mail links: a signed user id with a fingerprint of the account, valid for the time of its purpose.

The fingerprint is made of the password hash, the confirmation date and the last login: a new password, a confirmed
email or a login after the mail change it, so a token works once, and a second registration voids the old links.
"""

from datetime import timedelta

from django.core import signing
from django.utils.crypto import salted_hmac

from apps.users.constants import EMAIL_CONFIRMATION, EMAIL_CONFIRMATION_HOURS, PASSWORD_RESET, PASSWORD_RESET_MINUTES
from apps.users.errors import InvalidTokenError
from apps.users.models import User

LIFETIMES = {
    EMAIL_CONFIRMATION: timedelta(hours=EMAIL_CONFIRMATION_HOURS),
    PASSWORD_RESET: timedelta(minutes=PASSWORD_RESET_MINUTES),
}


def _salt(purpose: str) -> str:
    """The salt of the signature: a token signed for one purpose does not pass the check of another."""
    return f"apps.users.tokens.{purpose}"


def _fingerprint(user: User) -> str:
    """A hash of the account state that a token is bound to; the password hash itself does not get into the token."""
    state = f"{user.password}|{user.email_verified_at}|{user.last_login}"
    return salted_hmac(_salt("fingerprint"), state).hexdigest()


def make_token(user: User, purpose: str) -> str:
    """Return a token of the purpose for the user's mail link."""
    return signing.dumps({"user": str(user.pk), "state": _fingerprint(user)}, salt=_salt(purpose))


def read_token(token: str, purpose: str) -> User:
    """Return the active user of a valid token of the purpose; anything else raises InvalidTokenError."""
    try:
        data = signing.loads(token, salt=_salt(purpose), max_age=LIFETIMES[purpose])
        user = User.objects.get(pk=data["user"], is_active=True)
    except (signing.BadSignature, User.DoesNotExist) as exc:
        raise InvalidTokenError from exc
    if data["state"] != _fingerprint(user):
        raise InvalidTokenError
    return user
