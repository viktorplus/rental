"""Data migration: moves the summary of every AI rating into the table of summaries."""

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

# The model was asked for a summary in English.
LANGUAGE = "en"


def move_summaries(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Copy the summary of every rating; the next migration removes the old column.

    An empty summary gives no row: a missing one reads the same. A rating that has its row is left out, so a migration
    that stopped half-way runs again.
    """
    alias = schema_editor.connection.alias
    ListingRating = apps.get_model("reviews", "ListingRating")
    ListingRatingSummary = apps.get_model("reviews", "ListingRatingSummary")
    ListingRatingSummary.objects.using(alias).bulk_create(
        ListingRatingSummary(rating=rating, language=LANGUAGE, text=rating.summary)
        for rating in ListingRating.objects.using(alias).exclude(summary="").exclude(summaries__language=LANGUAGE))


def return_summaries(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Roll the migration back: put the English summaries into the ratings; the other languages have no place there."""
    summaries = apps.get_model("reviews", "ListingRatingSummary").objects.using(schema_editor.connection.alias)
    for summary in summaries.filter(language=LANGUAGE).select_related("rating"):
        summary.rating.summary = summary.text
        summary.rating.save(update_fields=["summary"])
    summaries.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('reviews', '0004_listing_rating_summaries'),
    ]

    operations = [
        migrations.RunPython(move_summaries, return_summaries),
    ]
