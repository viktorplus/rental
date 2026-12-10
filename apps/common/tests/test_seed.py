"""Tests of the seed command: repeated runs, --clear guard on a server, the password and the data rules."""

import os
import re
import secrets
import tempfile
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db.models import Count, Exists, F, OuterRef, Q
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.activity.models import ListingVisit, SearchRecord
from apps.bookings.choices import BookingStatus
from apps.bookings.constants import MAX_PENDING_BOOKINGS
from apps.bookings.models import Booking
from apps.bookings.repositories import BookingRepository
from apps.common.choices import Language
from apps.common.constants import DEMO_EMAIL_DOMAIN
from apps.common.demo.people import demo_users
from apps.common.demo.texts import DEMO_AI_MODEL, DESCRIPTIONS, KEYWORDS, REVIEW_POINTS, REVIEWS, TITLES
from apps.common.management.commands.seed import LANDLORDS, LISTINGS, SHOWCASE_OWNER, SHOWCASE_REVIEWS, TENANTS
from apps.common.tests.factories import create_booking, create_landlord, create_listing, create_staff, create_user
from apps.listings.choices import HousingType
from apps.listings.constants import MAX_GUESTS
from apps.listings.models import Address, City, District, Land, Listing, ListingPhoto, ListingTranslation
from apps.listings.services import ListingService
from apps.reviews.constants import AI_SUMMARY_MAX_LENGTH, REVIEW_WINDOW_DAYS
from apps.reviews.models import ListingRating, ListingRatingSummary, Review
from apps.reviews.repositories import ListingRatingRepository
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP

User = get_user_model()
# The password of the demo users, a new one in every run.
PASSWORD = secrets.token_urlsafe(16)


def seed(*args: str, debug: bool = True) -> str:
    """Run seed with PASSWORD in the environment and return what it printed; debug turns DEBUG on or off.

    The photos go to a temporary media folder that is removed afterwards.
    """
    out = StringIO()
    with (tempfile.TemporaryDirectory() as media, override_settings(DEBUG=debug, MEDIA_ROOT=media),
          mock.patch.dict(os.environ, {"SEED_USER_PASSWORD": PASSWORD})):
        call_command("seed", *args, stdout=out)
    return out.getvalue()


# Every table a second seed must leave as it was.
DEMO_MODELS = (Listing, ListingTranslation, ListingPhoto, Booking, Review, ListingRating, ListingRatingSummary,
               ListingVisit, SearchRecord)


class SeedCommandTests(TestCase):
    """What the command creates and how it protects itself."""

    def test_seed_twice_then_clear(self) -> None:
        """A second seed creates nothing and says so, --clear starts from scratch; bookings do not overlap."""
        seed()
        before = {model.__name__: model._base_manager.count() for model in DEMO_MODELS}
        out = seed()
        self.assertEqual(Land.objects.count(), 7)
        self.assertEqual(Listing.objects.count(), LISTINGS + 1)  # + create_showcase()
        self.assertEqual({model.__name__: model._base_manager.count() for model in DEMO_MODELS}, before)
        self.assertIn("Demo data is already there", out)

        seed("--clear")
        self.assertEqual(Listing.objects.count(), LISTINGS + 1)  # + create_showcase()
        landlords = User.objects.filter(groups__name=LANDLORD_GROUP)
        self.assertTrue(landlords.filter(groups__name=TENANT_GROUP).exists())
        overlap = Booking.objects.filter(listing=OuterRef("listing"), start_date__lt=OuterRef("end_date"),
                                         end_date__gt=OuterRef("start_date")).exclude(pk=OuterRef("pk"))
        self.assertFalse(Booking.objects.filter(Exists(overlap)).exists())
        self.assertTrue(Review.objects.exists())
        self.assertFalse(Review.objects.exclude(booking__status="completed").exists())

    def test_seed_over_a_demo_person_adds_only_the_missing_people(self) -> None:
        """A database that already has a demo person (l1@x.xx): places and people, no listings."""
        create_user(f"l1@{DEMO_EMAIL_DOMAIN}", LANDLORD_GROUP)
        out = seed()
        self.assertIn("Demo data is already there", out)
        self.assertEqual(Land.objects.count(), 7)
        self.assertEqual(demo_users().filter(email__endswith=f"@{DEMO_EMAIL_DOMAIN}").count(), LANDLORDS + TENANTS)
        for model in DEMO_MODELS:
            with self.subTest(model=model.__name__):
                self.assertFalse(model._base_manager.exists())

    def test_seed_makes_every_landlord_verified(self) -> None:
        """Every demo landlord is verified and in the landlord group; the others have no mark."""
        seed("--clear")
        landlords = User.objects.filter(groups__name=LANDLORD_GROUP)
        self.assertEqual(landlords.count(), 6)
        self.assertFalse(landlords.filter(landlord_verified_at__isnull=True).exists())
        others = User.objects.exclude(groups__name=LANDLORD_GROUP)
        self.assertEqual((others.count(), others.filter(landlord_verified_at__isnull=False).count()), (12, 0))

    def test_demo_users_log_in_by_short_emails(self) -> None:
        """The tenants are t1@x.xx - t12@x.xx, the landlords l1@x.xx - l6@x.xx; the password of seed lets them in."""
        seed("--clear")
        self.assertEqual(set(User.objects.values_list("email", flat=True)),
                         {*(f"t{i}@x.xx" for i in range(1, 13)), *(f"l{i}@x.xx" for i in range(1, 7))})
        # the login limit keeps its counters in the cache: attempts of other tests do not count
        cache.clear()
        for email, is_landlord in (("t1@x.xx", False), ("l1@x.xx", True)):
            with self.subTest(email=email):
                response = self.client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD})
                self.assertEqual(response.status_code, 200, response.content)
                bearer = {"HTTP_AUTHORIZATION": f"Bearer {response.json()['access']}"}
                self.assertEqual(self.client.get("/api/v1/auth/me/", **bearer).json()["is_landlord"], is_landlord)

    def test_seed_creates_exactly_the_demo_users(self) -> None:
        """Every user seed creates has an email of DEMO_EMAIL_DOMAIN and is in demo_users(), whom clear_demo deletes."""
        seed("--clear")
        emails = set(User.objects.values_list("email", flat=True))
        self.assertEqual({email.rpartition("@")[2] for email in emails}, {DEMO_EMAIL_DOMAIN})
        self.assertEqual(set(demo_users().values_list("email", flat=True)), emails)

    def test_demo_texts_are_russian_and_found_by_the_demo_searches(self) -> None:
        """Listings and reviews are in the original language, translations are machine ones; every search finds text."""
        seed("--clear")
        russian = re.compile("[а-яё]{3}")
        texts = [*Listing.objects.values_list("title", flat=True),
                 *Listing.objects.values_list("description", flat=True),
                 *Review.objects.exclude(comment="").values_list("comment", flat=True)]
        self.assertEqual([text for text in texts if not russian.search(text)], [])
        self.assertFalse(ListingTranslation.objects.filter(is_machine=False).exists())
        written = " ".join([*TITLES.values(), *(text for group in DESCRIPTIONS.values() for text in group)]).lower()
        self.assertEqual([word for word in KEYWORDS if word not in written], [])

    def test_demo_users_have_first_and_last_name(self) -> None:
        """Every demo user has a first and a last name."""
        seed("--clear")
        self.assertFalse(User.objects.filter(first_name="").exists())
        self.assertFalse(User.objects.filter(last_name="").exists())

    def test_seed_gives_one_live_listing_per_address(self) -> None:
        """Every address has exactly one listing."""
        seed("--clear")
        self.assertEqual(Listing.objects.values("address").distinct().count(), Listing.objects.count())

    def test_demo_addresses_have_coordinates(self) -> None:
        """Every demo address comes with its coordinates: the geocoder is off in tests and is not asked."""
        seed("--clear")
        self.assertTrue(Address.objects.exists())
        self.assertFalse(Address.objects.filter(Q(latitude=None) | Q(longitude=None)).exists())

    def test_seed_fills_guests_and_flats(self) -> None:
        """A booking has no more guests than the listing accepts; every listing but a house has an apartment."""
        seed("--clear")
        self.assertFalse(Booking.objects.filter(guests__gt=F("listing__max_guests")).exists())
        self.assertFalse(Listing.objects.filter(housing_type=HousingType.HOUSE).exclude(address__apartment="").exists())
        self.assertFalse(Listing.objects.exclude(housing_type=HousingType.HOUSE).filter(address__apartment="").exists())

    def test_seed_sets_max_guests_from_rooms(self) -> None:
        """A listing accepts two guests per room, but no more than the overall limit."""
        seed("--clear")
        for listing in Listing.objects.all():
            with self.subTest(rooms=listing.rooms):
                self.assertEqual(listing.max_guests, min(listing.rooms * 2, MAX_GUESTS))

    def test_seed_reviews_lie_inside_review_window(self) -> None:
        """Every review is of a stay that is over and ended no more than REVIEW_WINDOW_DAYS days ago."""
        seed("--clear")
        today = timezone.localdate()
        self.assertTrue(Review.objects.exists())
        self.assertFalse(Review.objects.filter(booking__end_date__lt=today - timedelta(days=REVIEW_WINDOW_DAYS))
                         .exists())
        self.assertFalse(Review.objects.filter(booking__end_date__gt=today).exists())

    def test_seed_rates_every_reviewed_pair_from_demo_texts(self) -> None:
        """Every pair with reviews has a demo rating: 2 x the mean stars, a summary in every language, no model."""
        seed("--clear")
        repository = ListingRatingRepository()
        ratings = ListingRating.objects.all()
        self.assertTrue(ratings.exists())
        self.assertEqual(ratings.count(), Review.objects.values("booking__listing__address", "booking__listing__owner")
                         .distinct().count())
        for rating in ratings.prefetch_related("summaries"):
            with self.subTest(address=rating.address_id):
                stars = [review.rating for review in repository.reviews_of_pair(rating.address_id, rating.owner_id)]
                self.assertEqual(rating.model_name, DEMO_AI_MODEL)
                self.assertEqual(rating.reviews_count, len(stars))
                self.assertAlmostEqual(float(rating.score), 2 * sum(stars) / len(stars), delta=0.05)
                summaries = {summary.language: summary.text for summary in rating.summaries.all()}
                self.assertEqual(set(summaries), set(Language.values))
                self.assertTrue(all(0 < len(text) <= AI_SUMMARY_MAX_LENGTH for text in summaries.values()))
                rating.full_clean()

    def test_every_demo_review_comment_has_a_rating_point_in_every_language(self) -> None:
        """A demo comment without its point would break the summary of the demo rating."""
        comments = [comment for texts in REVIEWS.values() for comment in texts]
        self.assertEqual(set(REVIEW_POINTS), set(comments))
        for comment in comments:
            self.assertEqual(set(REVIEW_POINTS[comment]), set(Language.values))

    def test_t1_can_write_edit_and_delete_a_review(self) -> None:
        """t1@x.xx has an own review open to edit and delete and a completed stay without a review.

        The stay without a review ended in the first half of the window: it stays open for a review for weeks after
        seed, not only on the day of the run.
        """
        seed("--clear")
        today = timezone.localdate()
        stays = Booking.objects.filter(tenant__email="t1@x.xx", status=BookingStatus.COMPLETED,
                                       end_date__range=(today - timedelta(days=REVIEW_WINDOW_DAYS), today))
        fresh_start = today - timedelta(days=REVIEW_WINDOW_DAYS // 2)
        self.assertTrue(stays.filter(reviews__isnull=True, end_date__gte=fresh_start).exists())
        review = Review.objects.filter(booking__in=stays).first()
        self.assertIsNotNone(review)
        self.assertEqual((review.can_edit(), review.can_delete()), (True, True))

    def test_showcase_listing_keeps_its_reviews_after_deletion(self) -> None:
        """l5@x.xx has one listing with SHOWCASE_REVIEWS and nothing ahead.

        It is translated, with photos and an AI rating; deleting it is allowed, and its reviews stay with the address.
        """
        seed()
        now = timezone.now()
        owner = User.objects.get(email=f"l{SHOWCASE_OWNER}@{DEMO_EMAIL_DOMAIN}")
        showcase = [listing for listing in Listing.objects.filter(owner=owner)
                    if not BookingRepository().has_upcoming(listing, now)
                    and sorted(Review.objects.filter(booking__listing=listing).values_list("rating", flat=True))
                    == sorted(stars for stars, _days in SHOWCASE_REVIEWS)]
        self.assertEqual(len(showcase), 1)
        listing = showcase[0]
        self.assertEqual(set(listing.translations.values_list("language", flat=True)), {"en", "de"})
        self.assertTrue(listing.photos.exists())
        self.assertTrue(ListingRating.objects.filter(address=listing.address, owner=owner).exists())
        ListingService().delete_listing(listing)
        self.assertFalse(Listing.objects.filter(pk=listing.pk).exists())
        self.assertEqual(Review.objects.filter(booking__listing__address=listing.address).count(),
                         len(SHOWCASE_REVIEWS))

    def test_night_price_comes_from_listing(self) -> None:
        """The night price of every booking is the price of its listing."""
        seed("--clear")
        self.assertTrue(Booking.objects.exists())
        self.assertFalse(Booking.objects.exclude(price_per_night=F("listing__price")).exists())

    def test_seed_data_follows_role_rules(self) -> None:
        """Nobody books their own housing; listing owners are landlords, booking tenants are tenants."""
        seed("--clear")
        self.assertTrue(Booking.objects.exists())
        self.assertFalse(Booking.objects.filter(tenant=F("listing__owner")).exists())
        for listing in Listing.objects.select_related("owner"):
            self.assertTrue(listing.owner.has_perm("listings.add_listing"), listing.owner.email)
        for tenant in User.objects.filter(bookings__isnull=False).distinct():
            self.assertTrue(tenant.has_perm("bookings.add_booking"), tenant.email)

    def test_every_demo_tenant_can_still_book(self) -> None:
        """After two runs every tenant has fewer waiting requests than the limit: a demo booking is not 409."""
        seed()
        seed()
        waiting = Q(bookings__status="pending", bookings__start_date__gte=timezone.localdate())
        counts = User.objects.annotate(waiting=Count("bookings", filter=waiting)).values_list("waiting", flat=True)
        self.assertTrue(any(counts))
        self.assertLess(max(counts), MAX_PENDING_BOOKINGS)

    def test_the_last_tenant_starts_without_waiting_requests(self) -> None:
        """t12, on whom the rules collection checks the request limit (5.8-5.11), waits on no request after seed."""
        seed("--clear")
        tenant = User.objects.get(email=f"t{TENANTS}@{DEMO_EMAIL_DOMAIN}")
        self.assertEqual(BookingRepository().count_pending(tenant, timezone.now()), 0)

    def test_hidden_listings_have_no_waiting_requests(self) -> None:
        """The seed command keeps the hiding rule: a hidden demo listing has no request waiting for an answer."""
        seed("--clear")
        hidden = Listing.objects.filter(is_active=False)
        self.assertTrue(hidden.exists())
        for listing in hidden:
            with self.subTest(listing=listing.title):
                self.assertEqual(BookingRepository().lock_waiting(listing, timezone.now()), [])

    def test_requests_a_tenant_already_has_count_towards_the_limit(self) -> None:
        """A staff member on a demo tenant's email (not a demo person) already waits on MAX - 1 requests.

        seed takes them as that tenant and gives no more requests: the limit counts the ones already there.
        """
        staff = create_staff(f"t3@{DEMO_EMAIL_DOMAIN}")
        listing = create_listing(owner=create_landlord())
        for week in range(MAX_PENDING_BOOKINGS - 1):
            create_booking(listing, staff, start_in=10 + week * 7)
        seed()
        self.assertEqual(BookingRepository().count_pending(staff, timezone.now()), MAX_PENDING_BOOKINGS - 1)

    def test_past_requests_expired_and_landlord_cancellations_have_reasons(self) -> None:
        """No request is left with a past check-in day: such ones are expired; some cancellations carry a reason."""
        seed("--clear")
        today = timezone.localdate()
        self.assertFalse(Booking.objects.filter(status="pending", start_date__lt=today).exists())
        self.assertTrue(Booking.objects.filter(status="expired", start_date__lt=today).exists())
        cancelled = Booking.objects.filter(status="cancelled")
        self.assertTrue(cancelled.exclude(cancellation_reason="").exists())
        self.assertTrue(cancelled.filter(cancellation_reason="").exists())

    def test_history_comes_from_logged_in_users_and_not_from_owners(self) -> None:
        """Visits and searches all have a demo user, as the API records them; no owner visits his own listing.

        A visit is a pair: the person opened the listing first and last at two moments in this order.
        """
        seed("--clear")
        self.assertTrue(ListingVisit.objects.exists())
        self.assertFalse(ListingVisit.objects.filter(first_viewed_at__gt=F("last_viewed_at")).exists())
        self.assertTrue(SearchRecord.objects.exists())
        self.assertFalse(ListingVisit.objects.filter(user__isnull=True).exists())
        self.assertFalse(SearchRecord.objects.filter(user__isnull=True).exists())
        self.assertFalse(ListingVisit.objects.filter(user=F("listing__owner")).exists())

    def test_seed_data_passes_full_clean(self) -> None:
        """Every object the command creates passes the full model check: fields, clean() and constraints."""
        seed("--clear")
        for model in (Land, City, District, Address, User, Listing, ListingTranslation, Booking, Review, ListingVisit,
                      SearchRecord):
            objects = list(model._default_manager.all())
            self.assertTrue(objects, model.__name__)
            for obj in objects:
                with self.subTest(model=model.__name__, pk=obj.pk):
                    obj.full_clean()

    def test_clear_refuses_to_run_without_debug(self) -> None:
        """--clear with DEBUG=False refuses to run and erases nothing."""
        seed()
        with self.assertRaises(CommandError):
            seed("--clear", debug=False)
        self.assertEqual(Listing.objects.count(), LISTINGS + 1)  # + create_showcase()

    def test_seed_requires_password(self) -> None:
        """Without SEED_USER_PASSWORD the command refuses in words and creates nothing."""
        with mock.patch.dict(os.environ, {"SEED_USER_PASSWORD": ""}), self.assertRaises(CommandError) as ctx:
            call_command("seed", stdout=StringIO())
        self.assertIn("SEED_USER_PASSWORD", str(ctx.exception))
        self.assertFalse(Land.objects.exists())
