import os
import secrets
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db.models import Exists, F, OuterRef
from django.test import TestCase, override_settings

from apps.bookings.models import Booking
from apps.listings.choices import HousingType
from apps.listings.models import Land, Listing
from apps.reviews.models import Review
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP

User = get_user_model()


def seed(*args, debug=True):
    with override_settings(DEBUG=debug), mock.patch.dict(os.environ, {"SEED_USER_PASSWORD": secrets.token_urlsafe(16)}):
        call_command("seed", *args, stdout=StringIO())


class SeedCommandTests(TestCase):
    def test_seed_twice_then_clear(self):
        seed()
        seed()
        self.assertEqual(Land.objects.count(), 7)
        self.assertEqual(Listing.objects.count(), 80)

        seed("--clear")
        self.assertEqual(Listing.objects.count(), 40)
        landlords = User.objects.filter(groups__name=LANDLORD_GROUP)
        self.assertTrue(landlords.filter(groups__name=TENANT_GROUP).exists())
        overlap = Booking.objects.filter(listing=OuterRef("listing"), start_date__lt=OuterRef("end_date"),
                                         end_date__gt=OuterRef("start_date")).exclude(pk=OuterRef("pk"))
        self.assertFalse(Booking.objects.filter(Exists(overlap)).exists())
        self.assertTrue(Review.objects.exists())
        self.assertFalse(Review.objects.exclude(booking__status="completed").exists())

    def test_seed_makes_verified_landlords_and_one_waiting(self):
        seed("--clear")
        landlords = User.objects.filter(groups__name=LANDLORD_GROUP)
        waiting = landlords.filter(landlord_verified_at__isnull=True)
        self.assertEqual((landlords.count(), waiting.count()), (6, 1))
        self.assertEqual(Listing.objects.filter(owner__in=waiting).count(), 1)
        others = User.objects.exclude(groups__name=LANDLORD_GROUP)
        self.assertEqual((others.count(), others.filter(landlord_verified_at__isnull=False).count()), (12, 0))

    def test_seed_gives_one_live_listing_per_address(self):
        seed("--clear")
        self.assertEqual(Listing.objects.values("address").distinct().count(), Listing.objects.count())

    def test_seed_fills_guests_and_flats(self):
        seed("--clear")
        self.assertFalse(Booking.objects.filter(guests__gt=F("listing__max_guests")).exists())
        self.assertFalse(Listing.objects.filter(housing_type=HousingType.HOUSE).exclude(address__apartment="").exists())
        self.assertFalse(Listing.objects.exclude(housing_type=HousingType.HOUSE).filter(address__apartment="").exists())

    def test_clear_refuses_to_run_without_debug(self):
        seed()
        with self.assertRaises(CommandError):
            seed("--clear", debug=False)
        self.assertEqual(Listing.objects.count(), 40)

    def test_seed_requires_password(self):
        with mock.patch.dict(os.environ, {"SEED_USER_PASSWORD": ""}), self.assertRaises(CommandError):
            call_command("seed", stdout=StringIO())
