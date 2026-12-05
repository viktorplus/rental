"""Tests of the migration that adds the date of the email confirmation."""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.apps.registry import Apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

OLD, NEW = "0006_moderator_reviews", "0007_user_email_verified_at"
JOINED = datetime(2026, 11, 2, 9, 30, tzinfo=ZoneInfo("Europe/Berlin"))


def migrate(name: str) -> Apps:
    """Bring the tables of the users app to this migration and return the models as they were then."""
    return MigrationExecutor(connection).migrate([("users", name)]).apps


def migrate_to_the_last() -> None:
    """Bring the tables back to the present models: the next tests need them."""
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes("users"))


class ConfirmExistingUsersTests(TransactionTestCase):
    """Every user who exists before the migration may still log in: the email counts as confirmed since joining."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def test_existing_users_get_the_date_they_joined(self) -> None:
        """A tenant and a superuser of the old table: after the migration both have email_verified_at = created_at."""
        self.addCleanup(migrate_to_the_last)
        users = migrate(OLD).get_model("users", "User").objects
        for email, superuser in (("anna@example.com", False), ("root@example.com", True)):
            user = users.create(email=email, first_name="Old", last_name="User", is_superuser=superuser)
            users.filter(pk=user.pk).update(created_at=JOINED)
        migrated = migrate(NEW).get_model("users", "User").objects
        self.assertEqual(sorted(migrated.values_list("email", "email_verified_at")),
                         [("anna@example.com", JOINED), ("root@example.com", JOINED)])
