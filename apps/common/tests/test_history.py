"""Tests of the change history: which models keep it, what it stores, the admin page that shows it."""

from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from simple_history.admin import SimpleHistoryAdmin

from apps.common.tests.factories import create_address, create_listing, create_user
from apps.listings.models import Listing
from apps.users.constants import TENANT_GROUP

User = get_user_model()

# The models whose records people change; the visit and search logs are a history themselves and keep none.
TRACKED_MODELS = {"User", "Land", "City", "District", "Address", "Listing", "Booking", "Review"}


class HistoryModelsTests(TestCase):
    """Every record model keeps its history, the logs do not, and the admin of each one shows it."""

    def test_record_models_keep_history_and_logs_do_not(self) -> None:
        """Exactly the record models have a history: a new model without one, or a log with one, fails here."""
        tracked = {model.__name__ for model in apps.get_models() if hasattr(model, "history")}
        self.assertEqual(tracked, TRACKED_MODELS)

    def test_admin_of_every_tracked_model_shows_history(self) -> None:
        """The admin class of every tracked model is a history admin: the record page has a "History" link."""
        for model in apps.get_models():
            if hasattr(model, "history"):
                with self.subTest(model=model.__name__):
                    self.assertIsInstance(admin.site.get_model_admin(model), SimpleHistoryAdmin)


class HistoryRecordTests(TestCase):
    """What the history stores."""

    def test_change_adds_record_with_new_values(self) -> None:
        """A change of a listing adds a record with the new title; the first record keeps the old one."""
        listing = create_listing(title="Altbau in Mitte")
        listing.title = "Loft in Mitte"
        listing.save()
        self.assertEqual([record.title for record in listing.history.all()], ["Loft in Mitte", "Altbau in Mitte"])

    def test_user_history_keeps_no_password_or_last_login(self) -> None:
        """The user history has no password hash and no last login time."""
        fields = {field.name for field in User.history.model._meta.get_fields()}
        self.assertIn("email", fields)
        self.assertNotIn("password", fields)
        self.assertNotIn("last_login", fields)

    def test_bulk_soft_delete_and_restore_are_recorded_per_listing(self) -> None:
        """Deleting and restoring listings as a queryset adds a record to the history of each of them."""
        listings = [create_listing(), create_listing(owner=create_user("second@example.com"))]
        selected = Listing.all_objects.filter(pk__in=[listing.pk for listing in listings])
        self.assertEqual(selected.delete(), 2)
        for listing in listings:
            self.assertIsNotNone(listing.history.first().deleted_at)
        self.assertEqual(selected.restore(), 2)
        for listing in listings:
            with self.subTest(listing=listing.pk):
                self.assertEqual([record.deleted_at is None for record in listing.history.all()],
                                 [True, False, True])

    def test_bulk_restore_is_all_or_none(self) -> None:
        """A restore that breaks a rule on the second record leaves the first one deleted and adds no history."""
        owner = create_user("owner@example.com")
        first = create_listing(owner=owner, title="A")
        taken = create_address()
        second = create_listing(owner=owner, address=taken, title="B")
        Listing.all_objects.filter(pk__in=[first.pk, second.pk]).delete()
        # a live listing at the address of the second one: restoring it breaks "one live listing per address"
        create_listing(owner=owner, address=taken, title="C")
        records = Listing.history.count()
        with self.assertRaises(IntegrityError):
            Listing.all_objects.filter(pk__in=[first.pk, second.pk]).order_by("title").restore()
        self.assertTrue(Listing.all_objects.get(pk=first.pk).is_deleted)
        self.assertEqual(Listing.history.count(), records)


class HistoryPageTests(TestCase):
    """The "History" page of a record in the admin."""

    def test_history_page_names_who_changed_the_record(self) -> None:
        """A change made on the admin form is listed on the history page with the email of the admin."""
        admin_user = User.objects.create_superuser(email="admin@example.com", first_name="Admin", last_name="User")
        tenant = create_user("tenant@example.com", TENANT_GROUP)
        self.client.force_login(admin_user)
        self.client.post(reverse("admin:users_user_change", args=[tenant.pk]), {
            "email": tenant.email, "first_name": "Anna", "last_name": "Berg", "is_active": "on",
            "groups": [group.pk for group in tenant.groups.all()],
        })
        self.assertEqual(tenant.history.first().history_user, admin_user)
        response = self.client.get(reverse("admin:users_user_history", args=[tenant.pk]))
        self.assertTemplateUsed(response, "simple_history/object_history.html")
        self.assertContains(response, "admin@example.com")

    @override_settings(SIMPLE_HISTORY_REVERT_DISABLED=True)
    def test_past_version_is_not_saved_when_revert_is_disabled(self) -> None:
        """With reverting turned off in the settings, a posted past version is 403 even for a superuser."""
        admin_user = User.objects.create_superuser(email="admin@example.com", first_name="Admin", last_name="User")
        listing = create_listing(title="Altbau in Mitte")
        version = listing.history.first().history_id
        listing.title = "Loft in Mitte"
        listing.save()
        self.client.force_login(admin_user)
        url = reverse("admin:listings_listing_simple_history", args=[listing.pk, version])
        response = self.client.post(url, {"title": "Altbau in Mitte"})
        self.assertEqual(response.status_code, 403)
        listing.refresh_from_db()
        self.assertEqual(listing.title, "Loft in Mitte")
