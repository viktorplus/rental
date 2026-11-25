from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.common.tests.factories import create_address, create_listing, create_staff
from apps.listings.models import District, Listing
from apps.reviews.tests.test_admin import autocomplete_query_count


class RestoreActionPermissionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.url = reverse("admin:listings_listing_changelist")
        cls.listing = create_listing()
        cls.listing.delete()

    def open_list_and_run_action(self, staff):
        self.client.force_login(staff)
        page = self.client.get(self.url)
        self.client.post(self.url, {"action": "restore", "_selected_action": [self.listing.pk]})
        return page

    def is_deleted(self):
        return Listing.all_objects.get(pk=self.listing.pk).deleted_at is not None

    def test_staff_with_view_permission_only_has_no_action(self):
        page = self.open_list_and_run_action(create_staff("viewer@example.com", "listings.view_listing"))
        self.assertNotContains(page, 'value="restore"')
        self.assertTrue(self.is_deleted())

    def test_staff_with_change_permission_restores(self):
        staff = create_staff("editor@example.com", "listings.view_listing", "listings.change_listing")
        page = self.open_list_and_run_action(staff)
        self.assertContains(page, 'value="restore"')
        self.assertFalse(self.is_deleted())


class LocationAutocompleteQueryTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin")
        cls.city = create_address().city

    def setUp(self):
        self.client.force_login(self.admin)

    def test_address_query_count_does_not_grow_with_rows(self):
        few = autocomplete_query_count(self.client, "listings", "listing", "address")
        for _ in range(4):
            create_address()
        many = autocomplete_query_count(self.client, "listings", "listing", "address")
        self.assertEqual(few, many)

    def test_district_query_count_does_not_grow_with_rows(self):
        District.objects.create(name="Mitte", city=self.city)
        few = autocomplete_query_count(self.client, "listings", "address", "district")
        for name in ("Pankow", "Wedding", "Moabit", "Neukölln"):
            District.objects.create(name=name, city=self.city)
        many = autocomplete_query_count(self.client, "listings", "address", "district")
        self.assertEqual(few, many)
