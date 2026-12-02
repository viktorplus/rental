"""Tests of the history: what happens to visits and searches on deletion, table names, the visit text."""

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase

from apps.activity.models import ListingVisit, SearchRecord
from apps.common.tests.factories import create_listing, create_user
from apps.users.constants import LANDLORD_GROUP


class HistoryOnDeleteTests(TestCase):
    """Deletion rules: visits go away with their listing, the user in the history becomes empty."""

    def test_hard_delete_of_listing_removes_its_visits(self) -> None:
        """Deleting a listing for real deletes its visits too."""
        listing = create_listing()
        ListingVisit.objects.create(listing=listing)
        listing.hard_delete()
        self.assertFalse(ListingVisit.objects.exists())

    def test_soft_delete_of_listing_keeps_visits(self) -> None:
        """Soft deletion of a listing leaves the visits alone."""
        listing = create_listing()
        ListingVisit.objects.create(listing=listing)
        listing.delete()
        self.assertEqual(ListingVisit.objects.count(), 1)

    def test_deleting_user_keeps_history_anonymous(self) -> None:
        """After the user is deleted the history stays, and the user in it is empty."""
        user = create_user("guest@example.com")
        SearchRecord.objects.create(keyword="berlin", user=user)
        ListingVisit.objects.create(listing=create_listing(), user=user)
        user.delete()
        self.assertEqual(list(SearchRecord.objects.values_list("keyword", "user")), [("berlin", None)])
        self.assertEqual(ListingVisit.objects.get().user, None)


class HistoryNamesTests(TestCase):
    """Names of the history relations and tables, and the visit text."""

    def test_history_reachable_by_new_names_in_old_tables(self) -> None:
        """Relations are named visits, listing_visits, search_records; tables are listing_views and search_queries."""
        user = create_user("guest@example.com", LANDLORD_GROUP)
        listing = create_listing(owner=user)
        visit = ListingVisit.objects.create(listing=listing, user=user)
        record = SearchRecord.objects.create(keyword="berlin", user=user)
        self.assertEqual((list(listing.visits.all()), list(user.listing_visits.all()), list(user.search_records.all())),
                         ([visit], [visit], [record]))
        self.assertTrue({"listing_views", "search_queries"} <= set(connection.introspection.table_names()))

    def test_visit_str_makes_no_queries(self) -> None:
        """str() of a loaded visit makes no queries: it shows the listing id, not the listing title."""
        ListingVisit.objects.create(listing=create_listing())
        visit = ListingVisit.objects.get()
        with self.assertNumQueries(0):
            str(visit)

    def test_keyword_limit_counts_characters_not_bytes(self) -> None:
        """KEYWORD_MAX_LENGTH Cyrillic letters fit the keyword and come back unchanged; one more fails on keyword."""
        record = SearchRecord(keyword="ж" * 255)
        record.full_clean()
        record.save()
        record.refresh_from_db()
        self.assertEqual(record.keyword, "ж" * 255)
        record.keyword += "ж"
        with self.assertRaises(ValidationError) as ctx:
            record.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"keyword"})
