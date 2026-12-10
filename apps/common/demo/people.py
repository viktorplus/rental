"""Who is a demo person and which address is a demo one: the rules seed, clear_demo and the mails share."""

from django.db.models import QuerySet

from apps.common.constants import DEMO_EMAIL_DOMAIN
from apps.users.models import User


DEMO_EMAIL_SUFFIX = f"@{DEMO_EMAIL_DOMAIN}"


def is_demo_email(email: str) -> bool:
    """Tell whether the address is a demo one: no mailbox stands behind it, so no mail goes there."""
    return email.lower().endswith(DEMO_EMAIL_SUFFIX)


def demo_users() -> QuerySet[User]:
    """Return the demo people: an email of DEMO_EMAIL_DOMAIN.

    A superuser or a staff member never is one.
    """
    return User.objects.filter(email__iendswith=DEMO_EMAIL_SUFFIX, is_superuser=False, is_staff=False)
