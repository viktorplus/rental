"""Who is a demo person: the rule seed and clear_demo share."""

from django.db.models import QuerySet

from apps.common.constants import DEMO_EMAIL_DOMAIN
from apps.users.models import User


def demo_users() -> QuerySet[User]:
    """Return the demo people: an email of DEMO_EMAIL_DOMAIN.

    A superuser or a staff member never is one.
    """
    return User.objects.filter(email__iendswith=f"@{DEMO_EMAIL_DOMAIN}", is_superuser=False, is_staff=False)
