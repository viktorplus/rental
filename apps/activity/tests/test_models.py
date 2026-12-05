"""Tests of the history: what happens to visits and searches on deletion, table names, the visit text."""

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.activity.models import ListingVisit, ListingVisitArchive, SearchRecord
from apps.common.tests.factories import create_listing, create_user
from apps.listings.models import Listing
from apps.users.constants import LANDLORD_GROUP
from apps.users.models import User


def visit(listing: Listing, user: User | None = None) -> ListingVisit:
    """Store the pair of this person and this listing as first and last seen now."""
    now = timezone.now()
    return ListingVisit.objects.create(listing=listing, user=user, first_viewed_at=now, last_viewed_at=now)


class HistoryOnDeleteTests(TestCase):
    """Deletion rules: visits go away with their listing, the user in the history becomes empty."""

    def test_hard_delete_of_listing_removes_its_visits(self) -> None:
        """Deleting a listing for real deletes its visits too."""
        listing = create_listing()
        visit(listing)
        listing.hard_delete()
        self.assertFalse(ListingVisit.objects.exists())

    def test_soft_delete_of_listing_keeps_visits(self) -> None:
        """Soft deletion of a listing leaves the visits alone."""
        listing = create_listing()
        visit(listing)
        listing.delete()
        self.assertEqual(ListingVisit.objects.count(), 1)

    def test_deleting_user_keeps_history_anonymous(self) -> None:
        """After the user is deleted the history stays, and the user in it is empty."""
        user = create_user("guest@example.com")
        SearchRecord.objects.create(keyword="berlin", user=user)
        visit(create_listing(), user)
        user.delete()
        self.assertEqual(list(SearchRecord.objects.values_list("keyword", "user")), [("berlin", None)])
        self.assertEqual(ListingVisit.objects.get().user, None)


class HistoryNamesTests(TestCase):
    """Names of the history relations and tables, and the visit text."""

    def test_history_reachable_by_new_names_in_old_tables(self) -> None:
        """Relations are visits, listing_visits, archived_visits, search_records; the archive keeps listing_views."""
        user = create_user("guest@example.com", LANDLORD_GROUP)
        listing = create_listing(owner=user)
        pair = visit(listing, user)
        old = ListingVisitArchive.objects.create(listing=listing, user=user)
        record = SearchRecord.objects.create(keyword="berlin", user=user)
        self.assertEqual((list(listing.visits.all()), list(user.listing_visits.all()), list(user.search_records.all())),
                         ([pair], [pair], [record]))
        self.assertEqual((list(listing.archived_visits.all()), list(user.archived_visits.all())), ([old], [old]))
        self.assertTrue({"listing_visits", "listing_views", "search_queries"}
                        <= set(connection.introspection.table_names()))

    def test_visit_str_makes_no_queries(self) -> None:
        """str() of a loaded visit makes no queries: it shows the listing id, not the listing title."""
        visit(create_listing())
        pair = ListingVisit.objects.get()
        with self.assertNumQueries(0):
            str(pair)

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
