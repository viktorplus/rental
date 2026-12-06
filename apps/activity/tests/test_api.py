"""Tests of the history and the popular lists: what is recorded, popular searches and listings, views_count."""

import itertools
import threading
from datetime import timedelta
from io import StringIO
from typing import Any
from unittest import mock, skipUnless

from django.db import connection, transaction
from django.db.models import QuerySet
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.activity.constants import KEYWORD_MAX_LENGTH, POPULAR_LIMIT
from apps.activity.models import ListingVisit, SearchRecord
from apps.activity.repositories import ListingVisitRepository
from apps.activity.services import ActivityService
from apps.common.management.commands.seed import Command as SeedCommand
from apps.common.tests.factories import (
    bearer,
    create_booking,
    create_landlord,
    create_listing,
    create_review,
    create_tenant,
    create_user,
)
from apps.listings.models import Listing
from apps.users.models import User

_visitors = itertools.count(1)


def visit(listing: Listing, user: User | None = None) -> ListingVisit:
    """Store the pair of this person and this listing as first and last seen now."""
    now = timezone.now()
    return ListingVisit.objects.create(listing=listing, user=user, first_viewed_at=now, last_viewed_at=now)


def add_visitors(listing: Listing, people: int) -> None:
    """Add the pair of the listing with each of this many new people."""
    for _ in range(people):
        visit(listing, create_user(f"visitor{next(_visitors)}@example.com"))


class HistoryTestCase(TestCase):
    """The common start: a verified landlord with a public listing and a tenant."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create the people and the listing."""
        cls.landlord = create_landlord()
        cls.tenant = create_tenant()
        cls.listing = create_listing(owner=cls.landlord)

    def get(self, url: str, user: User | None = None, **params: Any) -> Any:
        """Send GET as this user (None: without login)."""
        return self.client.get(url, params, **(bearer(user) if user else {}))


class SearchHistoryTests(HistoryTestCase):
    """GET listings/?search=: the first page of a logged-in user's search is recorded, in one form."""

    def test_keyword_is_recorded_in_one_form(self) -> None:
        """Spaces are squeezed, the case is lowered, the length is cut to the field limit; the user is kept."""
        table = [("  Berlin   Altbau ", "berlin altbau"), ("WG", "wg"), ("x" * 300, "x" * KEYWORD_MAX_LENGTH)]
        for search, keyword in table:
            with self.subTest(search=search[:20]):
                self.assertEqual(self.get("/api/v1/listings/", self.tenant, search=search).status_code, 200)
                record = SearchRecord.objects.latest("created_at")
                self.assertEqual((record.keyword, record.user), (keyword, self.tenant))

    def test_what_is_not_recorded(self) -> None:
        """No login, an empty or blank search, the second page, a 400 answer: nothing is recorded."""
        for _ in range(21):
            create_listing(owner=self.landlord, title="Altbau")
        self.get("/api/v1/listings/", None, search="altbau")
        self.get("/api/v1/listings/", self.tenant)
        self.get("/api/v1/listings/", self.tenant, search="   ")
        self.get("/api/v1/listings/", self.tenant, search="altbau", page=2)
        self.get("/api/v1/listings/", self.tenant, search="altbau", price_min="cheap")
        self.assertEqual(SearchRecord.objects.count(), 0)
        self.get("/api/v1/listings/", self.tenant, search="altbau", page=1)
        self.assertEqual(SearchRecord.objects.count(), 1)


class VisitHistoryTests(HistoryTestCase):
    """GET listings/{pk}/: a visit of a logged-in user who is not the owner is recorded."""

    def test_visit_is_recorded(self) -> None:
        """A tenant opens the card: one pair with the listing and the user, first seen = last seen."""
        self.assertEqual(self.get(f"/api/v1/listings/{self.listing.pk}/", self.tenant).status_code, 200)
        pair = ListingVisit.objects.get()
        self.assertEqual((pair.listing, pair.user), (self.listing, self.tenant))
        self.assertEqual(pair.first_viewed_at, pair.last_viewed_at)

    def test_repeated_visit_moves_only_the_last_date(self) -> None:
        """The card opened again: still one row of the pair, the first date stays, the last one is newer."""
        url = f"/api/v1/listings/{self.listing.pk}/"
        self.get(url, self.tenant)
        earlier = timezone.now() - timedelta(days=2)
        ListingVisit.objects.update(first_viewed_at=earlier, last_viewed_at=earlier)
        for _ in range(2):
            self.get(url, self.tenant)
        pair = ListingVisit.objects.get()
        self.assertEqual(pair.first_viewed_at, earlier)
        self.assertGreater(pair.last_viewed_at, earlier)
        self.get(f"/api/v1/listings/{create_listing(owner=self.landlord).pk}/", self.tenant)
        self.assertEqual(ListingVisit.objects.count(), 2)

    def test_second_first_visit_at_the_same_time_makes_no_duplicate(self) -> None:
        """Another request stores the pair between the lookup and the insert: still one row, no error, date moved."""
        repository = ListingVisitRepository()
        earlier = timezone.now() - timedelta(days=1)
        repository.touch(self.tenant, self.listing, earlier)
        real_get, missed = QuerySet.get, []

        def get_missing_once(queryset: QuerySet, *args: Any, **kwargs: Any) -> Any:
            """The first lookup does not see the pair yet, as in a request that started a moment earlier."""
            if not missed:
                missed.append(True)
                raise ListingVisit.DoesNotExist
            return real_get(queryset, *args, **kwargs)

        now = timezone.now()
        with mock.patch.object(QuerySet, "get", get_missing_once):
            repository.touch(self.tenant, self.listing, now)
        self.assertEqual(missed, [True])
        self.assertEqual(list(ListingVisit.objects.values_list("first_viewed_at", "last_viewed_at")), [(earlier, now)])

    def test_what_is_not_recorded(self) -> None:
        """No login, the owner, an unknown or another's hidden listing (404): no visit."""
        hidden = create_listing(owner=self.landlord, is_active=False)
        self.get(f"/api/v1/listings/{self.listing.pk}/")
        self.get(f"/api/v1/listings/{self.listing.pk}/", self.landlord)
        with self.assertLogs("apps.common.errors", "WARNING"):
            self.assertEqual(self.get(f"/api/v1/listings/{hidden.pk}/", self.tenant).status_code, 404)
        self.assertEqual(ListingVisit.objects.count(), 0)


@skipUnless(connection.vendor == "mysql", "SQLite writes one at a time: two requests at once are a MySQL test")
class ConcurrentFirstVisitTests(TransactionTestCase):
    """Two first visits of one person at the same moment, each in its own connection and transaction."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def test_two_first_visits_at_once_make_one_pair(self) -> None:
        """Both requests miss the pair and insert it at once: one row, no error in either request."""
        tenant, listing = create_tenant(), create_listing(owner=create_landlord())
        barrier, results, real_create = threading.Barrier(2, timeout=10), [], QuerySet.create

        def create_after_both_looked(queryset: QuerySet, **kwargs: Any) -> Any:
            """Insert only when both requests have looked for the pair and found none."""
            barrier.wait()
            return real_create(queryset, **kwargs)

        def open_card() -> None:
            try:
                with transaction.atomic():
                    ActivityService().record_visit(tenant, listing)
                results.append("ok")
            except Exception as error:  # noqa: BLE001 - the test reports any error of a request
                results.append(repr(error))
            finally:
                connection.close()  # every thread has its own connection to the database

        with mock.patch.object(QuerySet, "create", create_after_both_looked):
            threads = [threading.Thread(target=open_card) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(results, ["ok", "ok"])
        self.assertEqual(ListingVisit.objects.filter(listing=listing, user=tenant).count(), 1)


class PopularTests(HistoryTestCase):
    """activity/popular-searches/ and activity/popular-listings/: open to everyone, top POPULAR_LIMIT."""

    def test_popular_searches_top_by_count_ties_by_alphabet(self) -> None:
        """Keyword and count of people, the most searched first, a tie by the alphabet, not more than POPULAR_LIMIT."""
        people = [create_user(f"person{n}@example.com") for n in range(3)]
        counts = {"berlin": 3, "altbau": 2, "balkon": 2, **{f"word{n:02}": 1 for n in range(POPULAR_LIMIT)}}
        SearchRecord.objects.bulk_create([SearchRecord(keyword=keyword, user=user) for keyword, count in counts.items()
                                          for user in people[:count]])
        response = self.get("/api/v1/activity/popular-searches/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["count"], POPULAR_LIMIT)
        self.assertEqual(body["results"][:4], [{"keyword": "berlin", "count": 3}, {"keyword": "altbau", "count": 2},
                                               {"keyword": "balkon", "count": 2}, {"keyword": "word00", "count": 1}])

    def test_one_person_repeating_a_search_counts_once(self) -> None:
        """Ten searches of one person do not overtake a word two people searched: count is the number of people."""
        SearchRecord.objects.bulk_create([SearchRecord(keyword="spam", user=self.tenant) for _ in range(10)])
        SearchRecord.objects.bulk_create([SearchRecord(keyword="berlin", user=user)
                                          for user in (self.tenant, self.landlord)])
        body = self.get("/api/v1/activity/popular-searches/").json()
        self.assertEqual(body["results"], [{"keyword": "berlin", "count": 2}, {"keyword": "spam", "count": 1}])

    def test_keyword_of_deleted_user_drops_out(self) -> None:
        """The searches of a deleted user count nobody: a keyword only they searched is not in the list."""
        gone = create_user("gone@example.com")
        SearchRecord.objects.bulk_create([SearchRecord(keyword="berlin", user=user) for user in (self.tenant, gone)]
                                         + [SearchRecord(keyword="ghost", user=gone)])
        gone.delete()
        body = self.get("/api/v1/activity/popular-searches/").json()
        self.assertEqual(body["results"], [{"keyword": "berlin", "count": 1}])

    def test_popular_listings_only_public_by_visits(self) -> None:
        """The public listings visited by the most people first; a hidden listing with more does not come."""
        second = create_listing(owner=self.landlord, title="Second")
        hidden = create_listing(owner=self.landlord, title="Hidden", is_active=False)
        for listing, count in ((self.listing, 1), (second, 3), (hidden, 5)):
            add_visitors(listing, count)
        body = self.get("/api/v1/activity/popular-listings/").json()
        self.assertEqual([(item["title"], item["views_count"]) for item in body["results"]],
                         [("Second", 3), ("Altbau in Mitte", 1)])

    def test_open_to_everyone_and_read_only(self) -> None:
        """Without login 200; POST 405 method_not_allowed."""
        for url in ("/api/v1/activity/popular-searches/", "/api/v1/activity/popular-listings/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
                response = self.client.post(url, {}, **bearer(self.tenant))
                self.assertEqual((response.status_code, response.json()["code"]), (405, "method_not_allowed"))

    def test_query_count_does_not_depend_on_rows(self) -> None:
        """Both lists cost the same number of queries for N and 2N listings and searches."""
        def add(count: int) -> None:
            for _ in range(count):
                listing = create_listing(owner=self.landlord)
                visit(listing)
                SearchRecord.objects.create(keyword=f"word{SearchRecord.objects.count()}")

        for url in ("/api/v1/activity/popular-searches/", "/api/v1/activity/popular-listings/"):
            with self.subTest(url=url):
                add(3)
                with CaptureQueriesContext(connection) as before:
                    self.get(url)
                add(3)
                with CaptureQueriesContext(connection) as after:
                    self.get(url)
                self.assertEqual(len(after), len(before))


class ViewsCountTests(HistoryTestCase):
    """views_count in the catalog: ordering by it, and the two counters together are not inflated."""

    def test_ordering_by_views_count(self) -> None:
        """?ordering=-views_count puts the most visited first; ?ordering=views_count the least visited."""
        busy = create_listing(owner=self.landlord, title="Busy")
        add_visitors(busy, 4)
        add_visitors(self.listing, 1)
        for ordering, first in (("-views_count", "Busy"), ("views_count", "Altbau in Mitte")):
            with self.subTest(ordering=ordering):
                results = self.get("/api/v1/listings/", ordering=ordering).json()["results"]
                self.assertEqual(results[0]["title"], first)

    def test_both_counters_together_are_exact(self) -> None:
        """Three visitors and two reviews: views_count 3 and reviews_count 2, in the catalog and in the card."""
        add_visitors(self.listing, 3)
        for start_in in (-20, -10):
            create_review(create_booking(self.listing, self.tenant, start_in=start_in, status="completed"))
        catalog = self.get("/api/v1/listings/").json()["results"][0]
        card = self.get(f"/api/v1/listings/{self.listing.pk}/").json()
        for body in (catalog, card):
            self.assertEqual((body["views_count"], body["reviews_count"]), (3, 2))

    def test_one_person_repeating_a_visit_counts_once(self) -> None:
        """Three visits of one tenant and one of another: views_count 2, as popular searches count."""
        other = create_tenant("other.tenant@example.com")
        url = f"/api/v1/listings/{self.listing.pk}/"
        for user in (self.tenant, self.tenant, self.tenant, other):
            self.get(url, user)
        self.assertEqual(self.get(url).json()["views_count"], 2)

    def test_visits_of_a_deleted_user_count_nobody(self) -> None:
        """A deleted user's visits stay with user NULL and count nobody, as his searches do."""
        gone = create_user("gone@example.com")
        visit(self.listing, gone)
        gone.delete()
        self.assertEqual(self.get(f"/api/v1/listings/{self.listing.pk}/").json()["views_count"], 0)

    def test_api_and_seed_record_visits_by_one_rule(self) -> None:
        """ListingVisit.counts() decides for both: refused, the API records nothing and seed creates nothing."""
        with mock.patch.object(ListingVisit, "counts", return_value=False):
            self.get(f"/api/v1/listings/{self.listing.pk}/", self.tenant)
            SeedCommand(stdout=StringIO()).create_history([self.listing] * 5, [self.tenant])
        self.assertFalse(ListingVisit.objects.exists())
