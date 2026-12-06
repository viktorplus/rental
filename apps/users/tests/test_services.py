"""Tests of the user service without HTTP: registration in a transaction, the email race, profile and role."""

import threading
import time
from collections.abc import Iterable
from typing import Any
from unittest import mock, skipUnless

from django.contrib.auth.hashers import MD5PasswordHasher
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.test import TestCase, TransactionTestCase, override_settings

from apps.common.tests.factories import create_user
from apps.users.constants import LANDLORD_GROUP, PASSWORD_RESET, TENANT_GROUP
from apps.users.errors import InvalidTokenError
from apps.users.models import User
from apps.users.repositories import UserRepository
from apps.users.services import UserService
from apps.users.tokens import make_token

DATA = {"first_name": "Anna", "last_name": "Berg", "email": "anna@example.com", "password": "Kx9!veryStrong-pass",
        "is_landlord": False}


class CountingHasher(MD5PasswordHasher):
    """A fast test hasher that counts how many times a password was hashed."""

    algorithm = "counting_md5"
    calls = 0

    def encode(self, password: str, salt: str) -> str:
        """Count the call and hash the password like MD5PasswordHasher."""
        CountingHasher.calls += 1
        return super().encode(password, salt)


class RaceRepository(UserRepository):
    """Two registrations at the same moment: the first check sees the email as free, the other insert comes later."""

    def __init__(self) -> None:
        self.checks = 0

    def find_by_email(self, email: str) -> User | None:
        """Answer "free" to the first check; later checks see the database as it is."""
        self.checks += 1
        return super().find_by_email(email) if self.checks > 1 else None


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RegisterServiceTests(TestCase):
    """UserService.register: groups, hashed password, full_clean before save, one transaction; a taken email quietly."""

    def register(self, service: UserService | None = None, **data: Any) -> None:
        """Register a user with the default data and these changes."""
        (service or UserService()).register({**DATA, **data})

    def test_tenant_always_landlord_by_flag(self) -> None:
        """Without the flag only the tenant group; with it both groups; the password is stored as a hash."""
        self.register()
        self.register(email="lena@example.com", is_landlord=True)
        tenant, landlord = User.objects.get(email="anna@example.com"), User.objects.get(email="lena@example.com")
        self.assertEqual(list(tenant.groups.values_list("name", flat=True)), [TENANT_GROUP])
        self.assertCountEqual(landlord.groups.values_list("name", flat=True), [TENANT_GROUP, LANDLORD_GROUP])
        self.assertNotEqual(tenant.password, DATA["password"])
        self.assertTrue(tenant.check_password(DATA["password"]))

    def test_taken_email_changes_nothing_and_raises_nothing(self) -> None:
        """An email that exists: no error and no change, so the caller cannot tell it from a free one."""
        create_user("anna@example.com", first_name="Erste")
        self.register(first_name="Zweite")
        self.assertEqual(list(User.objects.values_list("first_name", flat=True)), ["Erste"])

    @override_settings(PASSWORD_HASHERS=["apps.users.tests.test_services.CountingHasher"])
    def test_password_is_hashed_for_free_and_taken_email(self) -> None:
        """The password is hashed once on both paths: a taken email takes about as long as a free one."""
        create_user("anna@example.com")
        for email in ("anna@example.com", "lena@example.com"):
            with self.subTest(email=email):
                CountingHasher.calls = 0
                self.register(email=email)
                self.assertEqual(CountingHasher.calls, 1)

    def test_race_on_unique_email_changes_nothing_too(self) -> None:
        """The check saw a free email, but the database refused the second record: no error, still one account."""
        create_user("anna@example.com")
        self.register(UserService(RaceRepository()))
        self.assertEqual(User.objects.filter(email="anna@example.com").count(), 1)

    def test_other_integrity_error_is_not_masked(self) -> None:
        """A database error that is not about a taken email stays itself: it is not swallowed as a taken email."""
        repository = UserRepository()
        with mock.patch.object(repository, "create", side_effect=IntegrityError("NOT NULL constraint failed")):
            with self.assertRaises(IntegrityError):
                self.register(UserService(repository))

    def test_failed_group_rolls_back_user(self) -> None:
        """Adding to a group failed: the new user is rolled back too, nobody stays without a role."""
        repository = UserRepository()
        with mock.patch.object(repository, "add_to_groups", side_effect=RuntimeError("group is missing")):
            with self.assertRaises(RuntimeError):
                self.register(UserService(repository))
        self.assertFalse(User.objects.exists())

    def test_model_rules_run_before_save(self) -> None:
        """full_clean() runs before save(): a user without a last name is not saved even without a serializer."""
        with self.assertRaises(ValidationError) as caught:
            self.register(last_name="")
        self.assertIn("last_name", caught.exception.message_dict)
        self.assertFalse(User.objects.exists())


class SlowUpdateRepository(UserRepository):
    """Holds every save of a user for a moment: two resets at once both pass the token check before either writes."""

    def update(self, user: User, fields: Iterable[str]) -> User:
        """Wait, then save as UserRepository does."""
        time.sleep(0.5)
        return super().update(user, fields)


@skipUnless(connection.vendor == "mysql", "SQLite has no row locks: SELECT ... FOR UPDATE is a MySQL test")
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ConcurrentResetTests(TransactionTestCase):
    """Two new passwords by one reset link at the same moment: the link works once."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def test_one_link_sets_the_password_once(self) -> None:
        """Both threads start together; one password is set, the other gets the InvalidTokenError of a used link."""
        user = create_user("anna@example.com", TENANT_GROUP, password="Old!pass-2026")
        token = make_token(user, PASSWORD_RESET)
        barrier, results = threading.Barrier(2), {}

        def reset(password: str) -> None:
            try:
                barrier.wait()
                UserService(SlowUpdateRepository()).reset_password(token, password)
                results[password] = "changed"
            except InvalidTokenError:
                results[password] = "invalid_token"
            finally:
                connection.close()  # every thread has its own connection to the database

        threads = [threading.Thread(target=reset, args=(password,)) for password in ("First!pass-2026",
                                                                                     "Second!pass-2026")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results.values()), ["changed", "invalid_token"])
        changed = next(password for password, result in results.items() if result == "changed")
        user.refresh_from_db()
        self.assertTrue(user.check_password(changed))


class ProfileServiceTests(TestCase):
    """UserService.update_profile and become_landlord."""

    def test_update_profile_saves_names(self) -> None:
        """The first and last name are saved."""
        user = create_user("tenant@example.com", TENANT_GROUP)
        UserService().update_profile(user, {"first_name": "Anna", "last_name": "Berg"})
        user.refresh_from_db()
        self.assertEqual((user.first_name, user.last_name), ("Anna", "Berg"))

    def test_become_landlord_twice_is_no_error(self) -> None:
        """The landlord group is added once; a second call changes nothing and raises nothing."""
        user = create_user("tenant@example.com", TENANT_GROUP)
        service = UserService()
        service.become_landlord(user)
        service.become_landlord(user)
        self.assertCountEqual(user.groups.values_list("name", flat=True), [TENANT_GROUP, LANDLORD_GROUP])
