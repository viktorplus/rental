"""Database queries for users."""

from collections.abc import Iterable
from uuid import UUID

from django.contrib.auth.models import Group
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.users.models import User


class UserRepository:
    """Queries for users and their groups: it knows the ORM, but neither HTTP nor the rules of the project."""

    def find_by_email(self, email: str) -> User | None:
        """Return the user with this email, in any case of letters, or None."""
        return User.objects.filter(email__iexact=email).first()

    def get(self, user_id: UUID, lock: bool = False) -> User:
        """Return the user with this pk; with lock the row stays locked to the end of the transaction."""
        return (User.objects.select_for_update() if lock else User.objects).get(pk=user_id)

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

    def remove_from_groups(self, user: User, names: Iterable[str]) -> None:
        """Take the user out of the groups with these names; a group the user is not in changes nothing."""
        user.groups.remove(*Group.objects.filter(name__in=names))

    def revoke_refresh_tokens(self, user: User) -> None:
        """Put every refresh token of the user that is not in the blacklist yet into it."""
        tokens = OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True)
        BlacklistedToken.objects.bulk_create([BlacklistedToken(token=token) for token in tokens], ignore_conflicts=True)
