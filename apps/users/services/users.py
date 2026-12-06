"""The user service: registration with the email confirmation, a new password, profile edit and the landlord role."""

import logging
from functools import partial
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.users.auth import can_log_in
from apps.users.constants import EMAIL_CONFIRMATION, LANDLORD_GROUP, PASSWORD_RESET, ROLE_GROUPS, TENANT_GROUP
from apps.users.errors import InvalidTokenError
from apps.users.models import User
from apps.users.repositories import UserRepository
from apps.users.services.mails import (
    in_mail_thread,
    send_confirmation,
    send_password_reset,
    send_taken_email_notice,
)
from apps.users.tokens import read_token

logger = logging.getLogger(__name__)


class UserService:
    """User rules: it returns data or raises an error, and knows nothing about HTTP."""

    def __init__(self, repository: UserRepository | None = None) -> None:
        # The repository is passed in from outside: a test can substitute its own.
        self.repository = repository or UserRepository()

    def register(self, data: dict[str, Any]) -> None:
        """Register a person from checked data: always a tenant, also a landlord with is_landlord.

        A free email gets a new user without confirmation and the confirmation link. An email that waits for its
        confirmation takes the names, password and role of this registration and gets a new link: the person who
        registered first may not be the owner. A confirmed email changes nothing; its owner learns about the attempt
        and gets a link to a new password. A user turned off or a staff member without confirmation gets nothing.
        Nothing is raised in any case: the caller answers all of them alike, so the answer does not tell who exists.
        The mails are queued in the transaction of the change and go after its commit.
        """
        groups = [TENANT_GROUP, LANDLORD_GROUP] if data["is_landlord"] else [TENANT_GROUP]
        user = User(email=data["email"], first_name=data["first_name"], last_name=data["last_name"])
        # The hash goes to the database, not the password itself. It is computed for a taken email too: hashing is
        # slow on purpose, and skipping it would let the response time tell a taken email from a free one.
        user.set_password(data["password"])
        # The model rules run before save(). Email uniqueness is left to the check below and to the database:
        # its unique index decides between two registrations that come at the same moment.
        user.full_clean(validate_unique=False, validate_constraints=False)  # guard: a taken email gets the same 202
        existing = self.repository.find_by_email(data["email"])
        if existing is None:
            self._create(user, groups)
            return
        # The account is read again under a lock: a confirmation that comes at the same moment either ends before
        # this decision (the account is confirmed, nothing is taken over) or waits for it (and the new password).
        with transaction.atomic():
            existing = self.repository.get(existing.pk, lock=True)
            if can_log_in(existing):
                send_taken_email_notice(existing)
            elif existing.is_active and not (existing.is_staff or existing.is_superuser):
                self._take_over(existing, user, groups)

    def _create(self, user: User, groups: list[str]) -> None:
        """Insert the new user with the groups and queue the mail with the confirmation link."""
        try:
            # One transaction: if adding to a group or queueing the mail fails, the new user is rolled back too.
            with transaction.atomic():
                self.repository.create(user)
                self.repository.add_to_groups(user, groups)
                send_confirmation(user)
        except IntegrityError:
            # Both requests found the email free, the unique index let only one of them in: now the email is there,
            # and this registration ends like any other with a taken email. Any other database error is not about
            # the email and stays itself.
            if self.repository.find_by_email(user.email) is not None:
                return
            raise
        logger.info("User %s registered, groups: %s", user.pk, ", ".join(groups))

    def _take_over(self, existing: User, user: User, groups: list[str]) -> None:
        """Give an unconfirmed user the names, password and role groups of the new registration and a new link.

        The new password hash changes the fingerprint of the account: the links of earlier mails stop working.
        """
        existing.first_name, existing.last_name, existing.password = user.first_name, user.last_name, user.password
        with transaction.atomic():
            self.repository.update(existing, ["first_name", "last_name", "password", "updated_at"])
            self.repository.remove_from_groups(existing, set(ROLE_GROUPS) - set(groups))
            self.repository.add_to_groups(existing, groups)
            send_confirmation(existing)
        logger.info("User %s registered again before the confirmation, groups: %s", existing.pk, ", ".join(groups))

    def confirm_email(self, token: str, password: str) -> None:
        """Confirm the email of the user of a confirmation token, if the password is the one of the account.

        The link proves the mailbox, the password proves the registration: a stranger who registered the email last
        put a password into the link that its owner does not know, so the owner's click does not let the stranger in.
        A bad token and a wrong password raise the same InvalidTokenError. The account stays locked from the check to
        the write: a second registration cannot change the password in between.
        """
        with transaction.atomic():
            user = read_token(token, EMAIL_CONFIRMATION, lock=True)
            if not user.check_password(password):
                raise InvalidTokenError
            user.email_verified_at = timezone.now()
            self.repository.update(user, ["email_verified_at", "updated_at"])
        logger.info("User %s confirmed the email", user.pk)

    def request_password_reset(self, email: str) -> None:
        """Mail a link to a new password to an active user with this email, confirmed or not; others get nothing.

        Nothing is raised for an unknown email: the caller answers alike, so the answer does not tell who exists. The
        request only hands the email to the mail thread, which looks for the user and queues the mail after the answer:
        the request does the same work for any email, so its time does not tell who exists either.
        """
        in_mail_thread(partial(self._queue_password_reset, email))

    def _queue_password_reset(self, email: str) -> None:
        """Queue the link to a new password for an active user with this email; runs in the mail thread."""
        user = self.repository.find_by_email(email)
        if user is not None and user.is_active:
            send_password_reset(user)

    def reset_password(self, token: str, password: str) -> None:
        """Set the new password of the user of a reset token and log them out everywhere.

        The link came to the mailbox, so the email counts as confirmed too. Every refresh token goes to the blacklist:
        whoever logged in with the old password cannot refresh any more. A bad token raises InvalidTokenError. The
        account stays locked from the check to the write: a second request with the same link waits, then finds the
        fingerprint changed and gets the error of a used link.
        """
        with transaction.atomic():
            user = read_token(token, PASSWORD_RESET, lock=True)
            user.set_password(password)
            fields = ["password", "updated_at"]
            if user.email_verified_at is None:
                # The link proves only the mailbox: the names and the landlord role came from whoever registered
                # the email last, maybe a stranger. The owner gets the account without them, as a plain tenant.
                user.email_verified_at = timezone.now()
                user.first_name = user.last_name = ""
                fields += ["email_verified_at", "first_name", "last_name"]
                self.repository.remove_from_groups(user, set(ROLE_GROUPS) - {TENANT_GROUP})
            self.repository.update(user, fields)
            self.repository.revoke_refresh_tokens(user)
        logger.info("User %s set a new password by the mail link", user.pk)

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
