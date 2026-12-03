"""Tests of the data migration that moves the AI summaries into their own table."""

from datetime import datetime
from importlib import import_module
from zoneinfo import ZoneInfo

from django.apps.registry import Apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.common.tests.factories import create_address, create_landlord

OLD, NEW = "0003_listingrating", "0006_remove_listingrating_summary"
# The summaries of two ratings before the move: one of them is empty.
TEXTS = {"8.4": "Quiet flat.", "5.0": ""}


def migrate(name: str) -> Apps:
    """Bring the tables of the reviews app to this migration and return the models as they were then."""
    return MigrationExecutor(connection).migrate([("reviews", name)]).apps


def migrate_to_the_last() -> None:
    """Bring the tables back to the present models: the next tests need them."""
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes("reviews"))


class MoveSummariesTests(TransactionTestCase):
    """Migrating there and back keeps every summary; an interrupted migration can run again."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def setUp(self) -> None:
        """Go back to the time of one summary per rating and store two ratings."""
        self.addCleanup(migrate_to_the_last)
        landlord = create_landlord()
        addresses = [create_address(apartment=str(number)) for number in range(len(TEXTS))]
        ratings = migrate(OLD).get_model("reviews", "ListingRating")
        for address, (score, text) in zip(addresses, TEXTS.items(), strict=True):
            ratings.objects.create(address_id=address.pk, owner_id=landlord.pk, score=score, summary=text,
                                   model_name="fake-model", reviews_count=1,
                                   computed_at=datetime(2026, 11, 24, 3, 0, tzinfo=ZoneInfo("Europe/Berlin")))

    def test_texts_survive_the_way_there_and_back(self) -> None:
        """A text becomes the English summary, an empty one no row; the way back gives the same texts."""
        moved = migrate(NEW).get_model("reviews", "ListingRatingSummary").objects
        self.assertEqual([(str(score), *row) for score, *row in moved.values_list("rating__score", "language", "text")],
                         [("8.4", "en", "Quiet flat.")])
        back = migrate(OLD).get_model("reviews", "ListingRating").objects
        self.assertEqual({str(score): text for score, text in back.values_list("score", "summary")}, TEXTS)

    def test_second_run_adds_nothing(self) -> None:
        """MySQL may stop between the data and the record of the migration: the next run finds the rows moved."""
        apps = migrate("0005_move_summaries")
        import_module("apps.reviews.migrations.0005_move_summaries").move_summaries(apps, connection.schema_editor())
        self.assertEqual(apps.get_model("reviews", "ListingRatingSummary").objects.count(), 1)
