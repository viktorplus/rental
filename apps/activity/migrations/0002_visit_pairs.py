"""Visits become pairs "person + listing"; the old rows stay untouched in listing_views as the archive."""

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Max, Min

# Pairs written per INSERT: a big archive does not go into one statement.
BATCH = 1000


def fill_pairs(apps, schema_editor) -> None:
    """Create one pair per person and listing of the archive, with its earliest and latest visit; delete nothing."""
    archive = apps.get_model("activity", "ListingVisitArchive")
    visit = apps.get_model("activity", "ListingVisit")
    # Rows without a user are visits of deleted people: they counted nobody before and stay only in the archive.
    pairs = (archive.objects.filter(user__isnull=False).order_by().values("listing_id", "user_id")
             .annotate(first=Min("created_at"), last=Max("created_at")))
    visit.objects.bulk_create(
        [visit(listing_id=pair["listing_id"], user_id=pair["user_id"], first_viewed_at=pair["first"],
               last_viewed_at=pair["last"]) for pair in pairs],
        batch_size=BATCH,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("activity", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # The table keeps its name (db_table): renaming the model changes nothing in the database.
        migrations.RenameModel(old_name="ListingVisit", new_name="ListingVisitArchive"),
        migrations.AlterModelOptions(
            name="listingvisitarchive",
            options={"ordering": ["-created_at"], "verbose_name": "Archived listing visit",
                     "verbose_name_plural": "Archived listing visits"},
        ),
        migrations.AlterField(
            model_name="listingvisitarchive",
            name="listing",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="archived_visits",
                                    to="listings.listing", verbose_name="listing"),
        ),
        migrations.AlterField(
            model_name="listingvisitarchive",
            name="user",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name="archived_visits", to=settings.AUTH_USER_MODEL,
                                    verbose_name="user"),
        ),
        migrations.CreateModel(
            name="ListingVisit",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="created at")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="updated at")),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("first_viewed_at", models.DateTimeField(verbose_name="first viewed at")),
                ("last_viewed_at", models.DateTimeField(verbose_name="last viewed at")),
                ("listing", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="visits",
                                              to="listings.listing", verbose_name="listing")),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                           related_name="listing_visits", to=settings.AUTH_USER_MODEL,
                                           verbose_name="user")),
            ],
            options={
                "verbose_name": "Listing visit",
                "verbose_name_plural": "Listing visits",
                "db_table": "listing_visits",
                "ordering": ["-last_viewed_at"],
                "constraints": [models.UniqueConstraint(fields=("listing", "user"), name="unique_listing_visit_pair")],
            },
        ),
        # Back: the pairs table is dropped by the step above, the archive was never changed.
        migrations.RunPython(fill_pairs, migrations.RunPython.noop),
    ]
