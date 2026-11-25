from django.db import connection
from django.test import TestCase

from apps.activity.models import ListingVisit, SearchRecord
from apps.common.tests.factories import create_listing, create_user


class HistoryOnDeleteTests(TestCase):

    def test_hard_delete_of_listing_removes_its_visits(self):
        listing = create_listing()
        ListingVisit.objects.create(listing=listing)
        listing.hard_delete()
        self.assertFalse(ListingVisit.objects.exists())

    def test_soft_delete_of_listing_keeps_visits(self):
        listing = create_listing()
        ListingVisit.objects.create(listing=listing)
        listing.delete()
        self.assertEqual(ListingVisit.objects.count(), 1)

    def test_deleting_user_keeps_history_anonymous(self):
        user = create_user("guest@example.com")
        SearchRecord.objects.create(keyword="berlin", user=user)
        ListingVisit.objects.create(listing=create_listing(), user=user)
        user.delete()
        self.assertEqual(list(SearchRecord.objects.values_list("keyword", "user")), [("berlin", None)])
        self.assertEqual(ListingVisit.objects.get().user, None)


class HistoryNamesTests(TestCase):
    def test_history_reachable_by_new_names_in_old_tables(self):
        user = create_user("guest@example.com")
        listing = create_listing(owner=user)
        visit = ListingVisit.objects.create(listing=listing, user=user)
        record = SearchRecord.objects.create(keyword="berlin", user=user)
        self.assertEqual((list(listing.visits.all()), list(user.listing_visits.all()), list(user.search_records.all())),
                         ([visit], [visit], [record]))
        self.assertTrue({"listing_views", "search_queries"} <= set(connection.introspection.table_names()))
