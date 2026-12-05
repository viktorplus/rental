"""Tests of the user model and the role groups."""

import os
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.common.tests.factories import create_listing, create_user
from apps.listings.models import Listing
from apps.users.constants import LANDLORD_GROUP, MODERATOR_GROUP, TENANT_GROUP

User = get_user_model()


class UserTests(TestCase):
    """Login by email, case-insensitive unique email, first and last name, role groups."""

    def test_groups_exist_after_migrate(self) -> None:
        """After the migrations the database has exactly the two role groups and the moderator group."""
        self.assertEqual(set(Group.objects.values_list("name", flat=True)),
                         {TENANT_GROUP, LANDLORD_GROUP, MODERATOR_GROUP})

    def test_email_is_login_and_domain_is_normalized(self) -> None:
        """The email is the login and is stored in lower case."""
        user = User.objects.create_user(email="Anna@Example.COM", first_name="Anna", last_name="Berg")
        self.assertEqual(user.email, "anna@example.com")
        self.assertEqual(User.USERNAME_FIELD, "email")

    def test_login_lookup_ignores_email_case(self) -> None:
        """At login the user is found by email in any case and with spaces at the edges."""
        user = User.objects.create_user(email="anna@example.com", first_name="Anna", last_name="Berg")
        self.assertEqual(User.objects.get_by_natural_key(" ANNA@Example.com "), user)

    def test_email_in_other_case_is_rejected_by_database(self) -> None:
        """The database refuses the same email in another case even past the manager."""
        User.objects.create(email="a@x.io", first_name="Anna", last_name="Berg")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create(email="A@x.io", first_name="Copy", last_name="Berg")

    def test_emails_differing_only_in_case_are_one_account(self) -> None:
        """Two emails that differ only in case are one and the same account."""
        User.objects.create_user(email="Anna@example.com", first_name="Anna", last_name="Berg")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(email="anna@EXAMPLE.com", first_name="Copy", last_name="Berg")

    def test_new_user_is_not_verified(self) -> None:
        """A new user has no landlord verification mark."""
        self.assertIsNone(create_user("anna@example.com").landlord_verified_at)

    def test_users_made_by_code_have_the_email_confirmed(self) -> None:
        """create_user and create_superuser confirm the email unless told otherwise; a bare model does not."""
        made = [User.objects.create_user(email="anna@example.com", first_name="Anna", last_name="Berg"),
                User.objects.create_superuser(email="root@example.com", first_name="Root", last_name="User")]
        self.assertEqual([user.email_verified_at is not None for user in made], [True, True])
        waiting = User.objects.create_user(email="lena@example.com", first_name="Lena", last_name="Berg",
                                           email_verified_at=None)
        self.assertIsNone(waiting.email_verified_at)
        self.assertIsNone(User(email="mia@example.com").email_verified_at)

    def test_user_with_listings_cannot_be_deleted(self) -> None:
        """A user who has listings cannot be deleted."""
        listing = create_listing()
        with self.assertRaises(ProtectedError):
            listing.owner.delete()
        self.assertEqual(Listing.objects.count(), 1)

    def test_email_is_unique(self) -> None:
        """A second user with the same email cannot be created."""
        User.objects.create_user(email="anna@example.com", first_name="Anna", last_name="Berg")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(email="anna@example.com", first_name="Copy", last_name="Berg")

    def test_user_can_have_both_roles(self) -> None:
        """One person can be both a tenant and a landlord."""
        user = create_user("both@example.com", TENANT_GROUP, LANDLORD_GROUP)
        self.assertEqual(user.groups.count(), 2)

    def test_last_name_is_required(self) -> None:
        """A user without a last name fails the full check with an error on the last_name field."""
        user = User(email="anna@example.com", first_name="Anna")
        user.set_unusable_password()
        with self.assertRaises(ValidationError) as ctx:
            user.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"last_name"})

    def test_name_limit_counts_characters_not_bytes(self) -> None:
        """150 Cyrillic letters fit a name and come back unchanged; 151 fail the full check on that field."""
        for field in ("first_name", "last_name"):
            with self.subTest(field=field):
                user = create_user(f"{field}@example.com")
                setattr(user, field, "ж" * 150)
                user.full_clean()
                user.save()
                user.refresh_from_db()
                self.assertEqual(getattr(user, field), "ж" * 150)
                setattr(user, field, "ж" * 151)
                with self.assertRaises(ValidationError) as ctx:
                    user.full_clean()
                self.assertEqual(set(ctx.exception.message_dict), {field})

    def test_createsuperuser_asks_first_and_last_name(self) -> None:
        """Without prompts createsuperuser creates a superuser with a last name and refuses to run without one."""
        env = {"DJANGO_SUPERUSER_EMAIL": "admin@example.com", "DJANGO_SUPERUSER_FIRST_NAME": "Admin",
               "DJANGO_SUPERUSER_LAST_NAME": "User", "DJANGO_SUPERUSER_PASSWORD": "test-password"}
        with mock.patch.dict(os.environ, env):
            call_command("createsuperuser", interactive=False, stdout=StringIO())
        admin = User.objects.get(email="admin@example.com")
        self.assertEqual((admin.first_name, admin.last_name, admin.is_superuser), ("Admin", "User", True))
        self.assertIsNotNone(admin.email_verified_at)
        with mock.patch.dict(os.environ, env), self.assertRaisesMessage(CommandError, "--last_name"):
            del os.environ["DJANGO_SUPERUSER_LAST_NAME"]
            call_command("createsuperuser", interactive=False, email="other@example.com", stdout=StringIO())


class GroupPermissionTests(TestCase):
    """Permissions of the role groups given by the data migration."""

    def codenames(self, group_name: str) -> set[str]:
        """Return the group permissions as "app.codename" strings."""
        permissions = Group.objects.get(name=group_name).permissions.select_related("content_type")
        return {f"{p.content_type.app_label}.{p.codename}" for p in permissions}

    def test_landlord_manages_listings_only(self) -> None:
        """A landlord manages listings only."""
        self.assertEqual(self.codenames(LANDLORD_GROUP),
                         {"listings.add_listing", "listings.change_listing", "listings.delete_listing"})

    def test_tenant_books_and_reviews_only(self) -> None:
        """A tenant can only book and leave reviews."""
        self.assertEqual(self.codenames(TENANT_GROUP), {"bookings.add_booking", "reviews.add_review"})

    def test_moderator_verifies_landlords_and_moderates_reviews(self) -> None:
        """A moderator verifies landlords, views users and listings; views and deletes reviews, photos, translations."""
        self.assertEqual(self.codenames(MODERATOR_GROUP),
                         {"users.verify_landlord", "users.view_user", "listings.view_listing",
                          "reviews.view_review", "reviews.delete_review",
                          "listings.view_listingphoto", "listings.delete_listingphoto",
                          "listings.view_listingtranslation", "listings.delete_listingtranslation"})

    def test_user_gets_permissions_from_group(self) -> None:
        """A user gets the permissions of their group and only them."""
        user = create_user("both@example.com", LANDLORD_GROUP)
        self.assertTrue(user.has_perm("listings.add_listing"))
        self.assertFalse(user.has_perm("bookings.add_booking"))
