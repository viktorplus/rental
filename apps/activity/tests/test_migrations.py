"""Tests of the migration that turns the visits into pairs "person + listing" and keeps the old rows as the archive."""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.apps.registry import Apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.common.repositories import count_people
from apps.common.tests.factories import create_listing, create_user

OLD, NEW = "0001_initial", "0002_visit_pairs"
BERLIN = ZoneInfo("Europe/Berlin")
DAY_1, DAY_2, DAY_3 = (datetime(2026, 11, day, 10, 0, tzinfo=BERLIN) for day in (1, 2, 3))


def migrate(name: str) -> Apps:
    """Bring the tables of the activity app to this migration and return the models as they were then."""
    return MigrationExecutor(connection).migrate([("activity", name)]).apps


def migrate_to_the_last() -> None:
    """Bring the tables back to the present models: the next tests need them."""
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes("activity"))


def people_per_listing(model: type) -> dict[object, int]:
    """Return listing id -> the number of different people who opened it, counted as views_count counts."""
    return dict(model.objects.order_by().values("listing").annotate(people=count_people("user"))
                .values_list("listing", "people"))


class VisitPairsMigrationTests(TransactionTestCase):
    """The old rows become pairs with their first and last date; the old table keeps every row."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def test_rows_of_a_pair_become_one_pair_and_the_archive_keeps_them_all(self) -> None:
        """Three rows of one pair give one pair DAY_1-DAY_3; a row of a deleted person gives no pair; none is lost."""
        self.addCleanup(migrate_to_the_last)
        anna, ben = create_user("anna@example.com"), create_user("ben@example.com")
        flat = create_listing()
        house = create_listing(owner=flat.owner, title="House")
        visits = migrate(OLD).get_model("activity", "ListingVisit").objects
        for listing, user, day in ((flat, anna, DAY_2), (flat, anna, DAY_1), (flat, anna, DAY_3), (flat, ben, DAY_2),
                                   (house, anna, DAY_3), (house, None, DAY_1), (house, None, DAY_2)):
            row = visits.create(listing_id=listing.pk, user_id=user.pk if user else None)
            visits.filter(pk=row.pk).update(created_at=day)
        before = people_per_listing(visits.model)

        apps = migrate(NEW)
        archive = apps.get_model("activity", "ListingVisitArchive")
        pairs = apps.get_model("activity", "ListingVisit").objects
        self.assertEqual(archive.objects.count(), 7)
        self.assertEqual(sorted(pairs.values_list("listing", "user", "first_viewed_at", "last_viewed_at")),
                         sorted([(flat.pk, anna.pk, DAY_1, DAY_3), (flat.pk, ben.pk, DAY_2, DAY_2),
                                 (house.pk, anna.pk, DAY_3, DAY_3)]))
        self.assertEqual(people_per_listing(pairs.model), before)
        self.assertEqual(before, {flat.pk: 2, house.pk: 1})
