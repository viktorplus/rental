"""Tests of the users admin: the "Add user" form, the "awaiting verification" filter, the "verify landlord" action."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.common.tests.factories import create_listing, create_staff, create_user
from apps.users.constants import LANDLORD_GROUP, MODERATOR_GROUP, TENANT_GROUP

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

    def test_superuser_without_groups_is_verified_as_landlord(self) -> None:
        """A superuser outside the role groups is a landlord, as in the catalog: the action marks them."""
        root = create_user("root@example.com", is_superuser=True)
        response = self.client.post(self.url, {"action": "verify_landlords",
                                               "_selected_action": [root.pk, self.tenant.pk]}, follow=True)
        self.assertContains(response, "Landlords verified: 1")
        root.refresh_from_db()
        self.tenant.refresh_from_db()
        self.assertIsNotNone(root.landlord_verified_at)
        self.assertIsNone(self.tenant.landlord_verified_at)

    def test_action_moves_updated_at(self) -> None:
        """The verification mark is a change of the user: updated_at gets the time of the action."""
        past = timezone.now() - timedelta(days=1)
        User.objects.filter(pk=self.waiting.pk).update(updated_at=past)
        self.client.post(self.url, {"action": "verify_landlords", "_selected_action": [self.waiting.pk]})
        self.waiting.refresh_from_db()
        self.assertGreater(self.waiting.updated_at, past)


class VerifyActionPermissionTests(TestCase):
    """The "verify landlord" action is available only to a user with the verify_landlord permission."""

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

    def test_staff_with_change_permission_only_has_no_action(self) -> None:
        """Changing users is not verifying landlords: without verify_landlord the action is absent."""
        page = self.open_list_and_run_action(create_staff("editor@example.com", "users.view_user",
                                                          "users.change_user"))
        self.assertNotContains(page, 'value="verify_landlords"')
        self.assertIsNone(self.waiting.landlord_verified_at)

    def test_change_form_does_not_set_mark(self) -> None:
        """A staff member who may change users but not verify landlords posts the mark in the form: it stays empty."""
        self.client.force_login(create_staff("editor@example.com", "users.view_user", "users.change_user"))
        change_url = reverse("admin:users_user_change", args=[self.waiting.pk])
        data = {"email": self.waiting.email, "first_name": "Test", "last_name": "User", "is_active": "on",
                "landlord_verified_at_0": "2026-01-01", "landlord_verified_at_1": "12:00:00"}
        self.assertEqual(self.client.post(change_url, data).status_code, 302)
        self.waiting.refresh_from_db()
        self.assertIsNone(self.waiting.landlord_verified_at)

    def test_staff_with_verify_permission_verifies(self) -> None:
        """A staff member with the verify_landlord permission sees the action and verifies the landlord."""
        page = self.open_list_and_run_action(create_staff("verifier@example.com", "users.view_user",
                                                          "users.verify_landlord"))
        self.assertContains(page, 'value="verify_landlords"')
        self.assertIsNotNone(self.waiting.landlord_verified_at)


class ModeratorTests(TestCase):
    """The moderator group: verifies landlords, views users and listings, deletes reviews, changes nothing else."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a moderator, a landlord awaiting verification and a tenant who is not a landlord."""
        cls.url = reverse("admin:users_user_changelist")
        cls.moderator = create_user("moderator@example.com", MODERATOR_GROUP, is_staff=True)
        cls.waiting = create_user("waiting@example.com", LANDLORD_GROUP)
        create_listing(owner=cls.waiting)
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)

    def setUp(self) -> None:
        """Log in to the admin as the moderator."""
        self.client.force_login(self.moderator)

    def verify(self, *users: User) -> HttpResponse:
        """Run the "verify landlord" action on these users and follow the redirect."""
        return self.client.post(self.url, {"action": "verify_landlords",
                                           "_selected_action": [user.pk for user in users]}, follow=True)

    def test_moderator_verifies_landlord_and_history_names_moderator(self) -> None:
        """The moderator marks the landlord; the history record of the change names the moderator."""
        self.assertContains(self.verify(self.waiting), "Landlords verified: 1")
        self.waiting.refresh_from_db()
        self.assertIsNotNone(self.waiting.landlord_verified_at)
        record = self.waiting.history.first()
        self.assertEqual((record.history_user, record.landlord_verified_at),
                         (self.moderator, self.waiting.landlord_verified_at))

    def test_user_without_landlord_role_gets_no_mark(self) -> None:
        """Selected together with a landlord, a tenant without the landlord role stays without the mark."""
        self.assertContains(self.verify(self.waiting, self.tenant), "Landlords verified: 1")
        self.tenant.refresh_from_db()
        self.assertIsNone(self.tenant.landlord_verified_at)

    def test_moderator_views_users_listings_and_reviews_only(self) -> None:
        """The moderator opens the lists of users, listings and reviews; bookings are closed to them."""
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:listings_listing_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:reviews_review_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:bookings_booking_changelist")).status_code, 403)

    def test_moderator_cannot_make_self_superuser(self) -> None:
        """The own user form is view only: posting it or a past version with is_superuser is refused."""
        change_url = reverse("admin:users_user_change", args=[self.moderator.pk])
        page = self.client.get(change_url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'name="is_superuser"')
        data = {"email": self.moderator.email, "first_name": "Test", "last_name": "User", "is_active": "on",
                "is_staff": "on", "is_superuser": "on"}
        self.assertEqual(self.client.post(change_url, data).status_code, 403)
        version = self.moderator.history.first().history_id
        revert_url = reverse("admin:users_user_simple_history", args=[self.moderator.pk, version])
        self.assertEqual(self.client.post(revert_url, data).status_code, 403)
        self.moderator.refresh_from_db()
        self.assertFalse(self.moderator.is_superuser)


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

    def test_added_user_has_the_email_confirmed(self) -> None:
        """An administrator wrote the email: the new user logs in without a confirmation link."""
        self.post_user()
        self.assertIsNotNone(User.objects.get(email="anna@example.com").email_verified_at)

    def test_form_without_last_name_is_refused(self) -> None:
        """Without a last name the form shows an error on last_name and creates nobody."""
        response = self.post_user(last_name="")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["adminform"].form.errors), ["last_name"])
        self.assertFalse(User.objects.filter(email="anna@example.com").exists())
