"""The user service: registration, profile edit and the landlord role."""

import logging
from typing import Any

from django.db import IntegrityError, transaction

from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User
from apps.users.repositories import UserRepository

logger = logging.getLogger(__name__)


class UserService:
    """User rules: it returns data or raises an error, and knows nothing about HTTP."""

    def __init__(self, repository: UserRepository | None = None) -> None:
        # The repository is passed in from outside: a test can substitute its own.
        self.repository = repository or UserRepository()

    def register(self, data: dict[str, Any]) -> None:
        """Create a user from checked registration data: always a tenant, also a landlord with is_landlord.

        A taken email changes nothing and raises nothing: the caller answers both cases alike, so a registration
        does not tell whether someone with this email already exists.
        """
        groups = [TENANT_GROUP, LANDLORD_GROUP] if data["is_landlord"] else [TENANT_GROUP]
        user = User(email=data["email"], first_name=data["first_name"], last_name=data["last_name"])
        # The hash goes to the database, not the password itself. It is computed for a taken email too: hashing is
        # slow on purpose, and skipping it would let the response time tell a taken email from a free one.
        user.set_password(data["password"])
        # The model rules run before save(). Email uniqueness is left to the check below and to the database:
        # its unique index decides between two registrations that come at the same moment.
        user.full_clean(validate_unique=False, validate_constraints=False)  # guard: a taken email gets the same 202
        if self.repository.email_exists(data["email"]):
            return
        try:
            # One transaction: if adding to a group fails, the new user is rolled back too.
            with transaction.atomic():
                self.repository.create(user)
                self.repository.add_to_groups(user, groups)
        except IntegrityError:
            # Both requests passed email_exists(), the unique index let only one of them in: now the email is
            # there, and this registration ends like any other with a taken email. Any other database error is
            # not about the email and stays itself.
            if self.repository.email_exists(data["email"]):
                return
            raise
        logger.info("User %s registered, groups: %s", user.pk, ", ".join(groups))

    def update_profile(self, user: User, data: dict[str, Any]) -> User:
        """Save the new first and last name of the user."""
        for field, value in data.items():
            setattr(user, field, value)
        user.full_clean()
        # updated_at is set by save() only when it is among the saved fields.
        return self.repository.update(user, [*data, "updated_at"])

    def become_landlord(self, user: User) -> User:
        """Add the user to the landlord group; a second call changes nothing. The admin verifies landlords apart."""
        self.repository.add_to_groups(user, [LANDLORD_GROUP])
        logger.info("User %s became a landlord", user.pk)
        # has_perm() remembers the permissions from before the new group: the answer needs the user read again.
        return self.repository.get(user.pk)
