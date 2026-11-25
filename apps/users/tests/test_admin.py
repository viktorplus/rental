from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.common.tests.factories import create_listing, create_staff, create_user
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP

User = get_user_model()


class VerificationAdminTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.url = reverse("admin:users_user_changelist")
        cls.admin = User.objects.create_superuser(email="admin@example.com", first_name="Admin")
        cls.waiting = create_user("waiting@example.com", LANDLORD_GROUP)
        create_listing(owner=cls.waiting)
        cls.no_listing = create_user("no-listing@example.com", LANDLORD_GROUP)
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)
        cls.verified = create_user("verified@example.com", LANDLORD_GROUP, landlord_verified_at=timezone.now())
        create_listing(owner=cls.verified)

    def setUp(self):
        self.client.force_login(self.admin)

    def emails_on_page(self, query=""):
        page = self.client.get(self.url + query).content.decode()
        return {u.email for u in User.objects.exclude(pk=self.admin.pk) if u.email in page}

    def test_filter_finds_landlords_with_listing_and_no_mark(self):
        self.assertEqual(self.emails_on_page("?verification=pending"), {"waiting@example.com"})

    def test_without_filter_everyone_is_listed(self):
        self.assertEqual(len(self.emails_on_page()), 4)

    def test_action_sets_mark_and_keeps_existing_one(self):
        first_mark = self.verified.landlord_verified_at
        response = self.client.post(self.url, {"action": "verify_landlords",
                                               "_selected_action": [self.waiting.pk, self.verified.pk]}, follow=True)
        self.assertContains(response, "Верифицировано владельцев: 1")
        self.waiting.refresh_from_db()
        self.verified.refresh_from_db()
        self.assertIsNotNone(self.waiting.landlord_verified_at)
        self.assertEqual(self.verified.landlord_verified_at, first_mark)
        self.assertEqual(self.emails_on_page("?verification=pending"), set())


class VerifyActionPermissionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.url = reverse("admin:users_user_changelist")
        cls.waiting = create_user("waiting@example.com", LANDLORD_GROUP)
        create_listing(owner=cls.waiting)

    def open_list_and_run_action(self, staff):
        self.client.force_login(staff)
        page = self.client.get(self.url)
        self.client.post(self.url, {"action": "verify_landlords", "_selected_action": [self.waiting.pk]})
        self.waiting.refresh_from_db()
        return page

    def test_staff_with_view_permission_only_has_no_action(self):
        page = self.open_list_and_run_action(create_staff("viewer@example.com", "users.view_user"))
        self.assertNotContains(page, 'value="verify_landlords"')
        self.assertIsNone(self.waiting.landlord_verified_at)

    def test_staff_with_change_permission_verifies(self):
        page = self.open_list_and_run_action(create_staff("editor@example.com", "users.view_user", "users.change_user"))
        self.assertContains(page, 'value="verify_landlords"')
        self.assertIsNotNone(self.waiting.landlord_verified_at)
