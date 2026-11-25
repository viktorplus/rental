from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.common.tests.factories import create_listing
from apps.listings.models import Listing
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP

User = get_user_model()


class UserTests(TestCase):
    def test_role_groups_exist_after_migrate(self):
        self.assertEqual(set(Group.objects.values_list("name", flat=True)), {TENANT_GROUP, LANDLORD_GROUP})

    def test_email_is_login_and_domain_is_normalized(self):
        user = User.objects.create_user(email="Anna@Example.COM", first_name="Anna")
        self.assertEqual(user.email, "anna@example.com")
        self.assertEqual(User.USERNAME_FIELD, "email")

    def test_login_lookup_ignores_email_case(self):
        user = User.objects.create_user(email="anna@example.com", first_name="Anna")
        self.assertEqual(User.objects.get_by_natural_key(" ANNA@Example.com "), user)

    def test_email_in_other_case_is_rejected_by_database(self):
        User.objects.create(email="a@x.io", first_name="Anna")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create(email="A@x.io", first_name="Copy")

    def test_emails_differing_only_in_case_are_one_account(self):
        User.objects.create_user(email="Anna@example.com", first_name="Anna")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(email="anna@EXAMPLE.com", first_name="Copy")

    def test_new_user_is_not_verified(self):
        user = User.objects.create_user(email="anna@example.com", first_name="Anna")
        self.assertIsNone(user.landlord_verified_at)

    def test_user_with_listings_cannot_be_deleted(self):
        listing = create_listing()
        with self.assertRaises(ProtectedError):
            listing.owner.delete()
        self.assertEqual(Listing.objects.count(), 1)

    def test_email_is_unique(self):
        User.objects.create_user(email="anna@example.com", first_name="Anna")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(email="anna@example.com", first_name="Copy")

    def test_user_can_have_both_roles(self):
        user = User.objects.create_user(email="both@example.com", first_name="Ben")
        user.groups.add(*Group.objects.filter(name__in=[TENANT_GROUP, LANDLORD_GROUP]))
        self.assertEqual(user.groups.count(), 2)


class GroupPermissionTests(TestCase):

    def codenames(self, group_name):
        permissions = Group.objects.get(name=group_name).permissions.select_related("content_type")
        return {f"{p.content_type.app_label}.{p.codename}" for p in permissions}

    def test_landlord_manages_listings_only(self):
        self.assertEqual(self.codenames(LANDLORD_GROUP),
                         {"listings.add_listing", "listings.change_listing", "listings.delete_listing"})

    def test_tenant_books_and_reviews_only(self):
        self.assertEqual(self.codenames(TENANT_GROUP), {"bookings.add_booking", "reviews.add_review"})

    def test_user_gets_permissions_from_group(self):
        user = User.objects.create_user(email="both@example.com", first_name="Ben")
        user.groups.add(Group.objects.get(name=LANDLORD_GROUP))
        self.assertTrue(user.has_perm("listings.add_listing"))
        self.assertFalse(user.has_perm("bookings.add_booking"))
