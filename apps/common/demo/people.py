"""Who is a demo person: the rule seed and clear_demo share."""

from django.db.models import Q, QuerySet

from apps.common.constants import DEMO_EMAIL_DOMAIN, OLD_DEMO_EMAIL_PATTERN
from apps.users.models import User


def demo_users() -> QuerySet[User]:
    """Return the demo people: an email of DEMO_EMAIL_DOMAIN or of OLD_DEMO_EMAIL_PATTERN (an earlier seed).

    A superuser or a staff member never is one.
    """
    emails = Q(email__iendswith=f"@{DEMO_EMAIL_DOMAIN}") | Q(email__iregex=OLD_DEMO_EMAIL_PATTERN)
    return User.objects.filter(emails, is_superuser=False, is_staff=False)
