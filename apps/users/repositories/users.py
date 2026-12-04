"""Database queries for users."""

from collections.abc import Iterable
from uuid import UUID

from django.contrib.auth.models import Group

from apps.users.models import User


class UserRepository:
    """Queries for users and their groups: it knows the ORM, but neither HTTP nor the rules of the project."""

    def email_exists(self, email: str) -> bool:
        """Answer whether a user with this email exists, in any case of letters."""
        return User.objects.filter(email__iexact=email).exists()

    def get(self, user_id: UUID) -> User:
        """Return the user with this pk."""
        return User.objects.get(pk=user_id)

    def create(self, user: User) -> User:
        """Insert a new user that the service has built and checked."""
        user.save()
        return user

    def update(self, user: User, fields: Iterable[str]) -> User:
        """Save only the given fields of the user."""
        user.save(update_fields=list(fields))
        return user

    def add_to_groups(self, user: User, names: Iterable[str]) -> None:
        """Add the user to the groups with these names; a group the user is already in stays as it is."""
        user.groups.add(*Group.objects.filter(name__in=names))
