"""Who may log in: the rule of the login (SIMPLE_JWT USER_AUTHENTICATION_RULE) and of the mails of the users app."""

from apps.users.models import User


def can_log_in(user: User | None) -> bool:
    """Tell whether the user may log in: an active account whose email is confirmed.

    Anyone else gets the same 401 no_active_account as a wrong password: the answer does not tell who exists.
    """
    return user is not None and user.is_active and user.email_verified_at is not None
