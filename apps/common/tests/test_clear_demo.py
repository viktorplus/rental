"""Tests of the clear_demo command: what it shows, what it deletes and what it never touches."""

import os
import secrets
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.activity.models import ListingVisit, ListingVisitArchive, SearchRecord
from apps.activity.repositories import ListingVisitRepository
from apps.bookings.models import Booking
from apps.common.constants import DEMO_EMAIL_DOMAIN
from apps.common.demo.people import demo_users
from apps.common.management.commands.seed import LANDLORDS, PHOTOS_DIR, TENANTS
from apps.common.tests.factories import (
    create_booking,
    create_listing,
    create_review,
    create_staff,
    create_tenant,
    create_user,
)
from apps.listings.models import Address, Listing, ListingPhoto
from apps.reviews.models import ListingRating, Review
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User

PASSWORD = secrets.token_urlsafe(16)
# The models with a history (django-simple-history) whose rows clear_demo deletes.
HISTORY_MODELS = (User, Listing, Booking, Review, Address)
# Every table the command may touch: a run without --yes leaves each of them as it was.
MODELS = (User, Listing, ListingPhoto, Booking, Review, ListingRating, ListingVisit, ListingVisitArchive, SearchRecord,
          Address, *(model.history.model for model in HISTORY_MODELS))


def clear_demo(*args: str) -> str:
    """Run clear_demo and return what it printed."""
    out = StringIO()
    call_command("clear_demo", *args, stdout=out)
    return out.getvalue()


def seed() -> None:
    """Run seed without --clear, as on a server."""
    with mock.patch.dict(os.environ, {"SEED_USER_PASSWORD": PASSWORD}):
        call_command("seed", stdout=StringIO())


# DEBUG=False: the command is meant for a server too, unlike seed --clear.
@override_settings(DEBUG=False)
class ClearDemoTests(TestCase):
    """A database with the demo data and with people the demo set lacks."""

    def setUp(self) -> None:
        """Seed, then add a real landlord who is a tenant too, a real tenant, a superuser and a staff member.

        The superuser and the staff member have emails of the demo domain: they still are not demo people.
        """
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media = Path(media.name)
        media_setting = override_settings(MEDIA_ROOT=media.name)
        media_setting.enable()
        self.addCleanup(media_setting.disable)
        seed()
        self.root = User.objects.create_superuser(email=f"root@{DEMO_EMAIL_DOMAIN}", first_name="Root",
                                                  last_name="User")
        self.staff = create_staff(f"staff@{DEMO_EMAIL_DOMAIN}")
        self.landlord = create_user("real.landlord@example.com", LANDLORD_GROUP, TENANT_GROUP,
                                    landlord_verified_at=timezone.now())
        self.tenant = create_tenant("real.tenant@example.com")
        self.own = create_listing(owner=self.landlord)
        photo = next(PHOTOS_DIR.glob("room-*.jpg"))
        self.own_photo = ListingPhoto.objects.create(listing=self.own, position=0,
                                                     image=ContentFile(photo.read_bytes(), name=photo.name))
        demo_tenant = demo_users().get(email=f"t1@{DEMO_EMAIL_DOMAIN}")
        demo_listing = Listing.objects.filter(owner__in=demo_users(), is_active=True).first()
        # Kept: the real tenant's bookings of the real listing and the review of a past one.
        self.own_bookings = {create_booking(self.own, self.tenant),
                             create_booking(self.own, self.tenant, start_in=-20, status="completed")}
        self.own_review = create_review(next(b for b in self.own_bookings if b.status == "completed"))
        # Deleted: a demo tenant's booking of the real listing, the real tenant's bookings of a demo listing and the
        # review of one of them.
        create_booking(self.own, demo_tenant, start_in=40)
        create_booking(demo_listing, self.tenant, start_in=200)
        create_review(create_booking(demo_listing, self.tenant, start_in=-200, status="completed"))
        visits, now = ListingVisitRepository(), timezone.now()
        for user, listing in ((self.tenant, self.own), (demo_tenant, self.own), (self.tenant, demo_listing)):
            visits.touch(user, listing, now)
            ListingVisitArchive.objects.create(listing=listing, user=user)
        SearchRecord.objects.create(keyword="berlin", user=self.tenant)
        # The AI rating of a demo landlord protects the landlord: it has to go first.
        ListingRating.objects.create(address=demo_listing.address, owner=demo_listing.owner, score="8.0",
                                     model_name="fake-model", reviews_count=1, computed_at=now)
        # Two demo addresses that real data still uses: a deleted listing of the real landlord and his AI rating.
        others = Listing.objects.filter(owner__in=demo_users()).exclude(pk=demo_listing.pk)
        self.deleted_own = create_listing(owner=self.landlord, address=others[0].address, deleted_at=now)
        ListingRating.objects.create(address=others[1].address, owner=self.landlord, score="7.0",
                                     model_name="fake-model", reviews_count=1, computed_at=now)
        self.kept_addresses = {self.own.address_id, others[0].address_id, others[1].address_id}

    def files(self) -> set[str]:
        """Return the names of the files in the media folder as the storage writes them."""
        return {path.relative_to(self.media).as_posix() for path in self.media.rglob("*") if path.is_file()}

    def test_without_yes_nothing_changes_and_the_counts_are_shown(self) -> None:
        """The plain run deletes nothing and names the demo people and other people's bookings and reviews."""
        before = ({model.__name__: model._base_manager.count() for model in MODELS}, self.files())
        out = clear_demo()
        self.assertEqual(({model.__name__: model._base_manager.count() for model in MODELS}, self.files()), before)
        lines = out.splitlines()
        self.assertIn(f"demo users: {LANDLORDS + TENANTS}", lines)
        self.assertIn("  of them other people's bookings of demo listings: 2", lines)
        self.assertIn("  of them other people's reviews of demo listings: 1", lines)
        self.assertIn("  of them demo tenants' bookings of other people's listings: 1", lines)
        self.assertEqual(lines[-1], "Nothing deleted. Run with --yes to delete.")

    def test_yes_deletes_only_the_demo_data_and_nothing_breaks(self) -> None:
        """--yes: real people and their data stay, the site answers, a second run finds nothing, seed works again."""
        with self.captureOnCommitCallbacks(execute=True):
            clear_demo("--yes")
        self.assertEqual(set(User.objects.values_list("email", flat=True)),
                         {self.root.email, self.staff.email, self.landlord.email, self.tenant.email})
        self.assertEqual(set(Listing.all_objects.all()), {self.own, self.deleted_own})
        self.assertEqual(set(Booking.objects.all()), self.own_bookings)
        self.assertEqual(list(Review.all_objects.all()), [self.own_review])
        self.assertEqual(self.files(), {self.own_photo.image.name})
        self.assertEqual(list(ListingRating.objects.values_list("owner", flat=True)), [self.landlord.pk])
        # Only the addresses real data uses stay; the history keeps only the rows of what stays.
        self.assertEqual(set(Address.objects.values_list("pk", flat=True)), self.kept_addresses)
        live = {model: set(model._base_manager.values_list("pk", flat=True)) for model in HISTORY_MODELS}
        for model in HISTORY_MODELS:
            with self.subTest(history=model.__name__):
                self.assertEqual(set(model.history.values_list("id", flat=True)), live[model])
        self.assertEqual(list(ListingVisit.objects.values_list("listing", "user")), [(self.own.pk, self.tenant.pk)])
        self.assertEqual(list(ListingVisitArchive.objects.values_list("listing", "user")),
                         [(self.own.pk, self.tenant.pk)])
        self.assertEqual(list(SearchRecord.objects.values_list("user", flat=True)), [self.tenant.pk])

        for url in ("/api/v1/listings/", f"/api/v1/listings/{self.own.pk}/", "/api/v1/activity/popular-listings/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.root)
        for name in ("admin:index", "admin:listings_listing_changelist", "admin:bookings_booking_changelist",
                     "admin:users_user_changelist", "admin:activity_listingvisit_changelist"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

        self.assertEqual(clear_demo().splitlines(), ["No demo data."])
        seed()
        self.assertEqual(demo_users().count(), LANDLORDS + TENANTS)


class DemoUsersTests(TestCase):
    """Who demo_users() counts: the short demo emails and those of earlier seed versions, never staff."""

    def test_old_demo_emails_are_demo_and_real_people_and_staff_are_not(self) -> None:
        """landlord1@example.com and tenant12@example.com are demo; anna@example.com, a superuser and staff are not.

        The superuser and the staff member have old demo emails: the role still keeps them out.
        """
        create_user("landlord1@example.com", LANDLORD_GROUP)
        create_tenant("tenant12@example.com")
        create_tenant("anna@example.com")
        create_tenant("my.landlord1@example.com")
        User.objects.create_superuser(email="landlord2@example.com", first_name="Root", last_name="User")
        create_staff("tenant3@example.com")
        self.assertEqual(set(demo_users().values_list("email", flat=True)),
                         {"landlord1@example.com", "tenant12@example.com"})
