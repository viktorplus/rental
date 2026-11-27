from django.test import TestCase

from apps.common.tests.factories import create_user
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.serializers import RegisterSerializer, UserSerializer


class RegisterSerializerTests(TestCase):
    def payload(self, **fields):
        return {"first_name": "Anna", "email": "Anna@Example.COM", "password": "Kx9!veryStrong-pass", **fields}

    def test_email_is_lowercased_and_landlord_defaults_false(self):
        serializer = RegisterSerializer(data=self.payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["email"], "anna@example.com")
        self.assertIs(serializer.validated_data["is_landlord"], False)

    def test_weak_password_is_rejected_at_password(self):
        serializer = RegisterSerializer(data=self.payload(password="12345678"))
        self.assertFalse(serializer.is_valid())
        self.assertEqual(list(serializer.errors), ["password"])

    def test_password_is_never_serialized(self):
        serializer = RegisterSerializer(data=self.payload())
        serializer.is_valid()
        self.assertNotIn("password", serializer.data)


class UserSerializerTests(TestCase):
    def test_groups_are_names(self):
        user = create_user("both@example.com", TENANT_GROUP, LANDLORD_GROUP)
        self.assertCountEqual(UserSerializer(user).data["groups"], [TENANT_GROUP, LANDLORD_GROUP])

    def test_email_is_ignored_on_write(self):
        user = create_user("old@example.com", TENANT_GROUP)
        serializer = UserSerializer(user, data={"email": "new@example.com", "first_name": "Neu"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        user.refresh_from_db()
        self.assertEqual((user.email, user.first_name), ("old@example.com", "Neu"))
