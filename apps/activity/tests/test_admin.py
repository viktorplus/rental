"""Tests of the history admin: lists make no extra queries, records are not added or changed by hand."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.activity.models import ListingVisit, ListingVisitArchive, SearchRecord
from apps.common.tests.admin_helpers import changelist_query_count
from apps.common.tests.factories import create_listing, create_user
from apps.users.constants import LANDLORD_GROUP


class HistoryAdminTests(TestCase):
    """Admin of listing visits and search queries."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a superuser and a listing owner."""
        cls.admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin",
                                                              last_name="User")
        cls.owner = create_user("owner@example.com", LANDLORD_GROUP)

    def setUp(self) -> None:
        """Log in to the admin as the superuser."""
        self.client.force_login(self.admin)

    def test_visit_list_query_count_does_not_grow_with_rows(self) -> None:
        """The number of visit list queries does not grow with the number of visits (list_select_related)."""
        def add_visits(count: int) -> None:
            """Add visits of new listings by new users."""
            for i in range(count):
                guest = create_user(f"guest{ListingVisit.objects.count()}-{i}@example.com")
                now = timezone.now()
                ListingVisit.objects.create(listing=create_listing(owner=self.owner), user=guest,
                                            first_viewed_at=now, last_viewed_at=now)

        add_visits(2)
        few = changelist_query_count(self.client, "activity_listingvisit")
        add_visits(4)
        many = changelist_query_count(self.client, "activity_listingvisit")
        self.assertEqual(few, many)

    def test_search_list_query_count_does_not_grow_with_rows(self) -> None:
        """The number of search list queries does not grow with the number of searches (list_select_related)."""
        def add_searches(count: int) -> None:
            """Add search queries by new users."""
            for i in range(count):
                guest = create_user(f"seeker{SearchRecord.objects.count()}-{i}@example.com")
                SearchRecord.objects.create(keyword="berlin", user=guest)

        add_searches(2)
        few = changelist_query_count(self.client, "activity_searchrecord")
        add_searches(4)
        many = changelist_query_count(self.client, "activity_searchrecord")
        self.assertEqual(few, many)

    def test_history_cannot_be_added_by_hand(self) -> None:
        """The add pages of history records are closed even for a superuser."""
        for name in ("activity_listingvisit_add", "activity_listingvisitarchive_add", "activity_searchrecord_add"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(f"admin:{name}")).status_code, 403)

    def test_archive_is_only_viewed(self) -> None:
        """The archive of the old visits opens and shows its rows; it is not changed and not deleted, even by hand."""
        old = ListingVisitArchive.objects.create(listing=create_listing(owner=self.owner))
        page = reverse("admin:activity_listingvisitarchive_change", args=[old.pk])
        self.assertContains(self.client.get(reverse("admin:activity_listingvisitarchive_changelist")), page)
        change = self.client.get(page)
        self.assertEqual(change.status_code, 200)
        self.assertFalse(change.context["has_change_permission"])
        self.assertEqual(self.client.post(reverse("admin:activity_listingvisitarchive_delete", args=[old.pk]),
                                          {"post": "yes"}).status_code, 403)
        self.assertTrue(ListingVisitArchive.objects.filter(pk=old.pk).exists())
