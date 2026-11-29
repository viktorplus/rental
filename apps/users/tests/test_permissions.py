"""Tests of the role permission classes, without HTTP: a request from APIRequestFactory and users from factories."""

from django.contrib.auth.models import AnonymousUser, Permission
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest
from django.test import TestCase
from rest_framework.test import APIRequestFactory

from apps.common.tests.factories import create_user
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User
from apps.users.permissions import HasModelPermission, IsLandlord, IsTenant


def request_by(user: User | AnonymousUser) -> HttpRequest:
    """Build a request that has already passed login as this user."""
    request = APIRequestFactory().get("/")
    request.user = user
    return request


class RolePermissionTests(TestCase):
    """What IsTenant and IsLandlord answer for every kind of user."""

    def test_answers_for_every_kind_of_user(self) -> None:
        """A role is a group permission; the superuser has every role, the inactive and anonymous ones have none."""
        # (user, IsTenant, IsLandlord)
        cases = {
            "anonymous": (AnonymousUser(), False, False),
            "inactive in both groups": (
                create_user("inactive@example.com", TENANT_GROUP, LANDLORD_GROUP, is_active=False), False, False,
            ),
            "superuser without groups": (create_user("admin@example.com", is_superuser=True), True, True),
            "tenant": (create_user("tenant@example.com", TENANT_GROUP), True, False),
            "landlord": (create_user("landlord@example.com", LANDLORD_GROUP), False, True),
            "both groups": (create_user("both@example.com", TENANT_GROUP, LANDLORD_GROUP), True, True),
            "no groups": (create_user("nobody@example.com"), False, False),
        }
        for name, (user, tenant, landlord) in cases.items():
            with self.subTest(user=name):
                request = request_by(user)
                self.assertIs(IsTenant().has_permission(request, None), tenant)
                self.assertIs(IsLandlord().has_permission(request, None), landlord)

    def test_roles_name_their_permissions(self) -> None:
        """Each role names a permission that exists in the database and that the data migration gave to its group."""
        for role, group in ((IsTenant, TENANT_GROUP), (IsLandlord, LANDLORD_GROUP)):
            with self.subTest(role=role.__name__):
                app_label, codename = role.permission.split(".")
                held = Permission.objects.filter(group__name=group, content_type__app_label=app_label,
                                                 codename=codename)
                self.assertTrue(held.exists(), role.permission)

    def test_denial_message_names_the_role(self) -> None:
        """The 403 text says which role is missing."""
        self.assertEqual((str(IsTenant.message), str(IsLandlord.message)),
                         ("Only a tenant can do this.", "Only a landlord can do this."))

    def test_subclass_without_permission_is_programmer_error(self) -> None:
        """A subclass that forgot to name its permission fails loudly instead of letting everyone in or no one."""

        class Forgotten(HasModelPermission):
            """A role class without a permission."""

        with self.assertRaises(ImproperlyConfigured):
            Forgotten().has_permission(request_by(create_user("tenant@example.com", TENANT_GROUP)), None)
