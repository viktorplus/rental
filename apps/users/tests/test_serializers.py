"""Tests of the user serializers: registration, profile and profile edit, without HTTP."""

from typing import Any

from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone

from apps.common.tests.factories import create_user
from apps.users.constants import LANDLORD_GROUP, MODERATOR_GROUP, TENANT_GROUP
from apps.users.serializers import ProfileUpdateSerializer, RegisterSerializer, UserSerializer

STRONG_PASSWORD = "Kx9!veryStrong-pass"


class RegisterSerializerTests(TestCase):
    """Input of a registration."""

    def payload(self, **fields: Any) -> dict[str, Any]:
        """Collect the registration input with a strong password typed twice."""
        return {"first_name": "Anna", "last_name": "Schmidt", "email": "Anna@Example.COM",
                "password": STRONG_PASSWORD, "password2": STRONG_PASSWORD, **fields}

    def errors(self, **fields: Any) -> dict[str, Any]:
        """Return the serializer errors for input that is known to be wrong."""
        serializer = RegisterSerializer(data=self.payload(**fields))
        self.assertFalse(serializer.is_valid())
        return serializer.errors

    def test_email_is_lowercased_and_landlord_defaults_false(self) -> None:
        """The email is lowered; without the is_landlord flag the person is a tenant."""
        serializer = RegisterSerializer(data=self.payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["email"], "anna@example.com")
        self.assertIs(serializer.validated_data["is_landlord"], False)

    def test_matching_passwords_pass_and_password2_is_dropped(self) -> None:
        """The same password twice passes; validated_data keeps the name, last name and one password."""
        serializer = RegisterSerializer(data=self.payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["last_name"], "Schmidt")
        self.assertEqual(serializer.validated_data["password"], STRONG_PASSWORD)
        self.assertNotIn("password2", serializer.validated_data)

    def test_last_name_is_required(self) -> None:
        """Without a last name, or with an empty one: an error on the last_name field."""
        payload = self.payload()
        del payload["last_name"]
        serializer = RegisterSerializer(data=payload)
        self.assertFalse(serializer.is_valid())
        self.assertEqual(list(serializer.errors), ["last_name"])
        self.assertEqual(list(self.errors(last_name="")), ["last_name"])

    def test_name_and_email_limits_are_those_of_the_user_table(self) -> None:
        """Names of 150 letters and an email of 254 characters pass; one character more is an error on that field."""
        email = "a" * 242 + "@example.com"
        self.assertTrue(RegisterSerializer(data=self.payload(first_name="ж" * 150, last_name="ж" * 150,
                                                             email=email)).is_valid())
        for field, value in (("first_name", "ж" * 151), ("last_name", "ж" * 151), ("email", "a" + email)):
            with self.subTest(field=field):
                self.assertIn(field, self.errors(**{field: value}))

    def test_different_passwords_are_rejected_at_password2(self) -> None:
        """Two different passwords: an error on the password2 field."""
        self.assertEqual(self.errors(password2=STRONG_PASSWORD + "x"), {"password2": ["Passwords do not match"]})

    def test_weak_password_is_rejected_at_password(self) -> None:
        """A weak password typed twice: Django's password checks give an error on the password field."""
        self.assertEqual(list(self.errors(password="12345678", password2="12345678")), ["password"])

    def test_passwords_are_never_serialized(self) -> None:
        """Both passwords are accepted but never appear in the output."""
        serializer = RegisterSerializer(data=self.payload())
        serializer.is_valid()
        self.assertNotIn("password", serializer.data)
        self.assertNotIn("password2", serializer.data)


class UserSerializerTests(TestCase):
    """A profile in an API response."""

    def test_groups_are_role_names_in_role_order(self) -> None:
        """A user in both roles gets both names, in the order of ROLE_GROUPS whatever order they were added in."""
        user = create_user("both@example.com", LANDLORD_GROUP, TENANT_GROUP)
        self.assertEqual(UserSerializer(user).data["groups"], [TENANT_GROUP, LANDLORD_GROUP])

    def test_groups_other_than_roles_are_not_shown(self) -> None:
        """The moderator group and a group made in the admin are not roles: the profile does not show them."""
        Group.objects.create(name="newsletter")
        user = create_user("staff@example.com", TENANT_GROUP, MODERATOR_GROUP, "newsletter")
        self.assertEqual(UserSerializer(user).data["groups"], [TENANT_GROUP])
        self.assertEqual(UserSerializer(create_user("nobody@example.com", "newsletter")).data["groups"], [])

    def test_all_fields_read_only(self) -> None:
        """A profile in a response has no writable field: a separate serializer edits the profile."""
        fields = UserSerializer().fields
        self.assertEqual([name for name, field in fields.items() if not field.read_only], [])


class ProfileUpdateSerializerTests(TestCase):
    """A profile edit: only the first and last name change."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a tenant whose profile the tests edit."""
        cls.user = create_user("old@example.com", TENANT_GROUP)

    def test_changes_first_and_last_name(self) -> None:
        """The first and last name are saved."""
        serializer = ProfileUpdateSerializer(self.user, data={"first_name": "Neu", "last_name": "Name"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.last_name), ("Neu", "Name"))

    def test_email_role_and_other_keys_are_ignored(self) -> None:
        """The email, groups and service fields in the input are neither read nor changed."""
        data = {"first_name": "Neu", "email": "new@example.com", "groups": [LANDLORD_GROUP], "is_staff": True,
                "is_superuser": True, "landlord_verified_at": timezone.now().isoformat(), "password": "x"}
        serializer = ProfileUpdateSerializer(self.user, data=data, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data, {"first_name": "Neu"})
        serializer.save()
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.email), ("Neu", "old@example.com"))
        self.assertEqual([group.name for group in self.user.groups.all()], [TENANT_GROUP])
        self.assertEqual((self.user.is_staff, self.user.is_superuser, self.user.landlord_verified_at),
                         (False, False, None))

    def test_only_last_name_can_be_sent(self) -> None:
        """In a partial edit the first name that was not sent stays the same."""
        serializer = ProfileUpdateSerializer(self.user, data={"last_name": "Schmidt"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.last_name), ("Test", "Schmidt"))

    def test_first_and_last_name_cannot_be_blank(self) -> None:
        """An empty first or last name: errors on both fields, the last name is required as well."""
        serializer = ProfileUpdateSerializer(self.user, data={"first_name": "", "last_name": ""}, partial=True)
        self.assertFalse(serializer.is_valid())
        self.assertEqual(sorted(serializer.errors), ["first_name", "last_name"])
