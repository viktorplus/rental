"""Tests of the users admin: the "Add user" form, the "awaiting verification" filter, the "verify landlord" action."""

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.common.tests.factories import create_listing, create_staff, create_user
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP

User = get_user_model()
PASSWORD = "Kx9!veryStrong-pass"


class VerificationAdminTests(TestCase):
    """The landlord verification filter and action for a superuser."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a superuser, a landlord awaiting verification and three users around them."""
        cls.url = reverse("admin:users_user_changelist")
        cls.admin = User.objects.create_superuser(email="admin@example.com", first_name="Admin", last_name="User")
        cls.waiting = create_user("waiting@example.com", LANDLORD_GROUP)
        create_listing(owner=cls.waiting)
        cls.no_listing = create_user("no-listing@example.com", LANDLORD_GROUP)
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)
        cls.verified = create_user("verified@example.com", LANDLORD_GROUP, landlord_verified_at=timezone.now())
        create_listing(owner=cls.verified)

    def setUp(self) -> None:
        """Log in to the admin as the superuser."""
        self.client.force_login(self.admin)

    def emails_on_page(self, query: str = "") -> set[str]:
        """Return the emails of the users visible on the list page."""
        page = self.client.get(self.url + query).content.decode()
        return {u.email for u in User.objects.exclude(pk=self.admin.pk) if u.email in page}

    def test_filter_finds_landlords_with_listing_and_no_mark(self) -> None:
        """The filter shows landlords with a listing and without the verification mark, and only them."""
        self.assertEqual(self.emails_on_page("?verification=pending"), {"waiting@example.com"})

    def test_without_filter_everyone_is_listed(self) -> None:
        """Without the filter the list has every user."""
        self.assertEqual(len(self.emails_on_page()), 4)

    def test_action_sets_mark_and_keeps_existing_one(self) -> None:
        """The action marks the waiting landlord and does not change the mark of an already verified one."""
        first_mark = self.verified.landlord_verified_at
        response = self.client.post(self.url, {"action": "verify_landlords",
                                               "_selected_action": [self.waiting.pk, self.verified.pk]}, follow=True)
        self.assertContains(response, "Landlords verified: 1")
        self.waiting.refresh_from_db()
        self.verified.refresh_from_db()
        self.assertIsNotNone(self.waiting.landlord_verified_at)
        self.assertEqual(self.verified.landlord_verified_at, first_mark)
        self.assertEqual(self.emails_on_page("?verification=pending"), set())


class VerifyActionPermissionTests(TestCase):
    """The "verify landlord" action is available only to a user with the permission to change users."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a landlord awaiting verification."""
        cls.url = reverse("admin:users_user_changelist")
        cls.waiting = create_user("waiting@example.com", LANDLORD_GROUP)
        create_listing(owner=cls.waiting)

    def open_list_and_run_action(self, staff: User) -> HttpResponse:
        """Open the list as this staff member, try to run the action and return the list page."""
        self.client.force_login(staff)
        page = self.client.get(self.url)
        self.client.post(self.url, {"action": "verify_landlords", "_selected_action": [self.waiting.pk]})
        self.waiting.refresh_from_db()
        return page

    def test_staff_with_view_permission_only_has_no_action(self) -> None:
        """A staff member with the view permission only neither sees nor runs the action."""
        page = self.open_list_and_run_action(create_staff("viewer@example.com", "users.view_user"))
        self.assertNotContains(page, 'value="verify_landlords"')
        self.assertIsNone(self.waiting.landlord_verified_at)

    def test_staff_with_change_permission_verifies(self) -> None:
        """A staff member with the change permission sees the action and verifies the landlord."""
        page = self.open_list_and_run_action(create_staff("editor@example.com", "users.view_user",
                                                          "users.change_user"))
        self.assertContains(page, 'value="verify_landlords"')
        self.assertIsNotNone(self.waiting.landlord_verified_at)


class AddUserFormTests(TestCase):
    """The "Add user" form asks for the first and last name and saves them."""

    def setUp(self) -> None:
        """Log in to the admin as a superuser."""
        self.client.force_login(User.objects.create_superuser(email="admin@example.com", first_name="Admin",
                                                              last_name="User"))

    def post_user(self, **fields: str) -> HttpResponse:
        """Send the "Add user" form for anna@example.com with these changes."""
        data = {"email": "anna@example.com", "first_name": "Anna", "last_name": "Berg", "password1": PASSWORD,
                "password2": PASSWORD, **fields}
        return self.client.post(reverse("admin:users_user_add"), data)

    def test_form_saves_first_and_last_name(self) -> None:
        """A filled form creates the user with the first and last name and a hashed password."""
        self.assertEqual(self.post_user().status_code, 302)
        user = User.objects.get(email="anna@example.com")
        self.assertEqual((user.first_name, user.last_name), ("Anna", "Berg"))
        self.assertTrue(user.check_password(PASSWORD))

    def test_form_without_last_name_is_refused(self) -> None:
        """Without a last name the form shows an error on last_name and creates nobody."""
        response = self.post_user(last_name="")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["adminform"].form.errors), ["last_name"])
        self.assertFalse(User.objects.filter(email="anna@example.com").exists())
