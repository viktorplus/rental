"""The seed command: fills the database with demo data (Russian texts, real German addresses, photos)."""

import os
import random
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.utils import timezone
from faker import Faker

from apps.activity.models import ListingVisit, SearchRecord
from apps.bookings.choices import BookingStatus
from apps.bookings.constants import MAX_PENDING_BOOKINGS
from apps.bookings.models import Booking, books_own_listing, stay_is_over
from apps.bookings.repositories import BookingRepository
from apps.common import demo
from apps.common.constants import DEMO_EMAIL_DOMAIN
from apps.common.demo.addresses import ADDRESSES
from apps.common.demo.people import demo_users
from apps.common.demo.texts import (
    CANCELLATION_REASONS,
    DEMO_AI_MODEL,
    DESCRIPTIONS,
    KEYWORDS,
    NO_COMMENTS,
    REVIEW_POINTS,
    REVIEWS,
    SUMMARY_OPENINGS,
    TITLES,
    TRANSLATED,
)
from apps.listings.choices import HousingType
from apps.listings.constants import MAX_GUESTS
from apps.listings.models import Address, City, District, Land, Listing, ListingPhoto, ListingTranslation
from apps.listings.repositories import ListingPhotoRepository
from apps.reviews.constants import REVIEW_WINDOW_DAYS
from apps.reviews.models import ListingRating, ListingRatingSummary, Review, review_window_closed
from apps.reviews.repositories import ListingRatingRepository
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User

fake = Faker("de_DE")

GERMANY = {
    "Bayern": {"München": ["Schwabing", "Maxvorstadt", "Sendling"], "Nürnberg": [], "Augsburg": []},
    "Berlin": {"Berlin": ["Mitte", "Kreuzberg", "Prenzlauer Berg"]},
    "Hamburg": {"Hamburg": ["Altona", "Eimsbüttel"]},
    "Hessen": {"Frankfurt am Main": ["Sachsenhausen", "Bornheim"], "Wiesbaden": []},
    "Nordrhein-Westfalen": {"Köln": ["Ehrenfeld", "Deutz"], "Düsseldorf": [], "Dortmund": []},
    "Baden-Württemberg": {"Stuttgart": [], "Heidelberg": [], "Freiburg im Breisgau": []},
    "Sachsen": {"Dresden": ["Neustadt", "Altstadt"], "Leipzig": []},
}
ROOMS = {HousingType.APARTMENT: (1, 5), HousingType.HOUSE: (3, 8), HousingType.STUDIO: (1, 1),
         HousingType.ROOM: (1, 1)}
LANDLORDS = 6
TENANTS = 12
BOTH_ROLES = 2
LISTINGS = 40
SEARCHES = 80
# One start for random and Faker: every seed makes the same listings, prices, bookings and reviews, so the demo set
# and the Postman runs on it are the same after every reset; the booking dates still count from the day of the run.
RANDOM_SEED = 2026
# The listing of l5@x.xx with reviews and no upcoming booking (create_showcase): stars of each review and the days since
# its check-out, one review per tenant from t3@x.xx on.
SHOWCASE_OWNER = 5
SHOWCASE_REVIEWS = ((5, 40), (4, 25), (2, 12))
SHOWCASE_NIGHTS = 3
PHOTOS_DIR = Path(demo.__file__).parent / "photos"
# Photos of a demo listing in their order: for each kind one of the files PHOTOS_DIR/<kind>-*.jpg.
PHOTO_KINDS = {
    HousingType.APARTMENT: ("apartment", "bedroom", "kitchen", "bathroom"),
    HousingType.HOUSE: ("house", "bedroom", "kitchen", "bathroom"),
    HousingType.STUDIO: ("studio", "bathroom"),
    HousingType.ROOM: ("room", "kitchen", "bathroom"),
}


class Command(BaseCommand):
    """Create lands, cities, users, listings, bookings, reviews and history."""

    help = "Fill the database with demo data"

    def add_arguments(self, parser: CommandParser) -> None:
        """The only flag --clear: erase the data first."""
        parser.add_argument("--clear", action="store_true", help="Delete demo data before filling")

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        """Check the environment and create the data step by step; all in one transaction."""
        if options["clear"] and not settings.DEBUG:
            raise CommandError("--clear deletes data and is not allowed when DEBUG=False (a server). "
                               "Run it only on your own computer.")
        password = os.environ.get("SEED_USER_PASSWORD")
        if not password:
            raise CommandError("Set SEED_USER_PASSWORD in .env")
        random.seed(RANDOM_SEED)
        Faker.seed(RANDOM_SEED)
        if options["clear"]:
            self.clear()
        # A second run on the same database would double the listings, bookings and history: it only adds what is
        # missing of the places, the demo people and the translations of the demo listings.
        filled = demo_users().exists()

        cities = self.create_places()
        landlords, tenants = self.create_users(password)
        if filled:
            self.create_translations()
            self.stdout.write(self.style.WARNING(
                "Demo data is already there: no listings, photos, bookings, reviews, visits or searches created. "
                "To fill it anew: clear_demo --yes, then seed (or seed --clear on your own computer)."))
            return
        listings = self.create_listings(cities, landlords)
        showcase = self.create_showcase(cities, landlords, tenants)
        self.create_translations()
        self.create_photos(listings)
        bookings = self.create_bookings(listings, tenants)
        self.create_reviews(bookings, tenants[0])
        self.create_ai_ratings()
        self.create_history(listings, landlords + tenants)
        # Last: its photos take their random numbers after the rest of the demo set.
        self.create_photos([showcase])

    def clear(self) -> None:
        """Erase all data but the superusers, in an order that breaks no relation."""
        ListingVisit.objects.all().delete()
        SearchRecord.objects.all().delete()
        ListingRating.objects.all().delete()
        # Review.objects would only mark live reviews as deleted: the bookings below would stay protected.
        Review.all_objects.all().hard_delete()
        Booking.objects.all().delete()
        # Photos one by one, as the API deletes them: the files leave the media folder after the commit.
        photos = ListingPhotoRepository()
        for photo in ListingPhoto.objects.all():
            photos.delete(photo)
        Listing.all_objects.all().hard_delete()
        Address.objects.all().delete()
        District.objects.all().delete()
        City.objects.all().delete()
        Land.objects.all().delete()
        User.objects.filter(is_superuser=False).delete()
        self.stdout.write(self.style.WARNING("Old data deleted"))

    def create_places(self) -> list[City]:
        """Create the lands, cities and districts of GERMANY; return the cities."""
        cities = []
        for land_name, land_cities in GERMANY.items():
            land, _ = Land.objects.get_or_create(name=land_name)
            for city_name, districts in land_cities.items():
                city, _ = City.objects.get_or_create(land=land, name=city_name)
                for district_name in districts:
                    District.objects.get_or_create(city=city, name=district_name)
                cities.append(city)
        self.stdout.write(self.style.SUCCESS(
            f"Lands: {Land.objects.count()}, cities: {City.objects.count()}, districts: {District.objects.count()}"))
        return cities

    def create_users(self, password: str) -> tuple[list[User], list[User]]:
        """Create landlords (already verified) and tenants, one password, emails confirmed; return both lists."""
        password_hash = make_password(password)
        # Demo people have no mailbox to open a confirmation link: their emails count as confirmed from the start.
        confirmed_at = timezone.now()
        tenant_group = Group.objects.get(name=TENANT_GROUP)
        landlord_group = Group.objects.get(name=LANDLORD_GROUP)

        def user(email: str, verified: bool = False) -> User:
            """Find the user by email or create them with a first and last name; verified ones get the date."""
            obj, _ = User.objects.get_or_create(email=email.lower(), defaults={
                "first_name": fake.first_name(), "last_name": fake.last_name(), "password": password_hash,
                "email_verified_at": confirmed_at,
                "landlord_verified_at": timezone.now() - timedelta(days=random.randint(1, 60)) if verified else None,
            })
            return obj

        landlords = [user(f"l{i}@{DEMO_EMAIL_DOMAIN}", verified=True) for i in range(1, LANDLORDS + 1)]
        tenants = [user(f"t{i}@{DEMO_EMAIL_DOMAIN}") for i in range(1, TENANTS + 1)]
        landlord_group.user_set.add(*landlords)
        tenant_group.user_set.add(*tenants, *landlords[:BOTH_ROLES])
        tenants += landlords[:BOTH_ROLES]
        self.stdout.write(self.style.SUCCESS(
            f"Users: {LANDLORDS} landlords (all verified), {TENANTS} tenants, {BOTH_ROLES} in both groups "
            f"(password from SEED_USER_PASSWORD); demo users in the database: {demo_users().count()} "
            f"(clear_demo deletes them)"))
        return landlords, tenants

    def create_listings(self, cities: list[City], landlords: list[User]) -> list[Listing]:
        """Create LISTINGS listings; at most one live listing per address."""
        listings = []
        city_by_name = {city.name: city for city in cities}
        for _index in range(LISTINGS):
            while True:
                # The type is picked anew on every try: once every building has a house listing, a flat still fits.
                housing_type = random.choice(HousingType.values)
                city_name, district_name, street, number, postal_code, latitude, longitude = random.choice(ADDRESSES)
                city = city_by_name[city_name]
                district = city.districts.filter(name=district_name).first()
                address, _ = Address.objects.get_or_create(
                    city=city, postal_code=postal_code, street=street, house_number=number,
                    apartment="" if housing_type == HousingType.HOUSE else str(random.randint(1, 40)),
                    defaults={"district": district, "latitude": latitude, "longitude": longitude},
                )
                if not Listing.objects.filter(address=address).exists():
                    break
            rooms = random.randint(*ROOMS[housing_type])
            listings.append(Listing.objects.create(
                owner=random.choice(landlords),
                address=address,
                title=TITLES[housing_type].format(rooms=rooms, place=district or city),
                description=random.choice(DESCRIPTIONS[housing_type]),
                price=Decimal(random.randrange(3500, 25000, 50)) / 100,
                rooms=rooms,
                max_guests=min(rooms * 2, MAX_GUESTS),
                housing_type=housing_type,
                is_active=random.random() > 0.1,
            ))
        self.stdout.write(self.style.SUCCESS(f"Listings: {len(listings)} created"))
        return listings

    def create_showcase(self, cities: list[City], landlords: list[User], tenants: list[User]) -> Listing:
        """Create the listing of l5@x.xx with SHOWCASE_REVIEWS, a low one among them, and no upcoming booking.

        Its owner can delete it and list it anew at the same address: the reviews stay with the pair "address + owner"
        and come with previous_listing (the rules collection shows it). It draws no random number, so the rest of the
        demo set stays as it was; the address is the first one of ADDRESSES without a demo listing.
        """
        today = timezone.localdate()
        used = set(Address.objects.values_list("street", "house_number"))
        city_name, district_name, street, number, postal_code, latitude, longitude = next(
            entry for entry in ADDRESSES if (entry[2], entry[3]) not in used)
        city = next(city for city in cities if city.name == city_name)
        district = city.districts.filter(name=district_name).first()
        address = Address.objects.create(city=city, district=district, postal_code=postal_code, street=street,
                                         house_number=number, apartment="1", latitude=latitude, longitude=longitude)
        kind, rooms = HousingType.APARTMENT, 2
        listing = Listing.objects.create(
            owner=landlords[SHOWCASE_OWNER - 1], address=address,
            title=TITLES[kind].format(rooms=rooms, place=district or city), description=DESCRIPTIONS[kind][0],
            price=Decimal("85.00"), rooms=rooms, max_guests=min(rooms * 2, MAX_GUESTS), housing_type=kind)
        bookings = [Booking(listing=listing, tenant=tenant, start_date=today - timedelta(days=days + SHOWCASE_NIGHTS),
                            end_date=today - timedelta(days=days), guests=2, status=BookingStatus.COMPLETED,
                            price_per_night=listing.price)
                    for (_stars, days), tenant in zip(SHOWCASE_REVIEWS, tenants[2:], strict=False)]
        Booking.objects.bulk_create(bookings)
        Review.objects.bulk_create([Review(booking=booking, rating=stars, comment=REVIEWS[stars][0])
                                    for (stars, _days), booking in zip(SHOWCASE_REVIEWS, bookings, strict=True)])
        self.stdout.write(self.style.SUCCESS(
            f"Listing with reviews and no upcoming booking: {listing.title}, {address}, owner {listing.owner.email}"))
        return listing

    def create_translations(self) -> None:
        """Give the demo listings the machine translations of TRANSLATED they lack: the model is not asked for them.

        A listing whose text is not the demo text any more (its owner has changed it) is left to translate_listings.
        """
        translations = []
        listings = (Listing.objects.filter(owner__in=demo_users())
                    .select_related("address__city", "address__district__city").prefetch_related("translations"))
        for listing in listings:
            kind, place = listing.housing_type, listing.address.district or listing.address.city
            descriptions = DESCRIPTIONS[kind]
            if (listing.title != TITLES[kind].format(rooms=listing.rooms, place=place)
                    or listing.description not in descriptions):
                continue
            index = descriptions.index(listing.description)
            stored = {item.language for item in listing.translations.all()}
            translations += [
                ListingTranslation(listing=listing, language=language, is_machine=True, source_hash=listing.text_hash(),
                                   title=texts["titles"][kind].format(rooms=listing.rooms, place=place),
                                   description=texts["descriptions"][kind][index])
                for language, texts in TRANSLATED.items() if language not in stored]
        ListingTranslation.objects.bulk_create(translations)
        self.stdout.write(self.style.SUCCESS(f"Listing translations: {len(translations)} created"))

    def create_photos(self, listings: list[Listing]) -> None:
        """Give every listing the photos of its housing type (PHOTO_KINDS) as files in the media folder."""
        count = 0
        for listing in listings:
            for position, kind in enumerate(PHOTO_KINDS[listing.housing_type]):
                photo = random.choice(list(PHOTOS_DIR.glob(f"{kind}-*.jpg")))
                ListingPhoto.objects.create(listing=listing, position=position,
                                            image=ContentFile(photo.read_bytes(), name=photo.name))
                count += 1
        self.stdout.write(self.style.SUCCESS(f"Listing photos: {count} created"))

    def create_bookings(self, listings: list[Listing], tenants: list[User]) -> list[Booking]:
        """Create chains of bookings without overlaps: from 150-180 days ago up to 120 days ahead."""
        today = timezone.localdate()
        bookings = []
        # Waiting requests per tenant: each tenant stays below the limit, so a demo booking of any tenant is not
        # 409 pending_limit_reached. The count starts from the requests already there, counted as the service counts
        # them: a staff member on a demo email is not a demo person, so seed goes on and takes them as a tenant.
        repository = BookingRepository()
        waiting = Counter({tenant.pk: repository.count_pending(tenant, timezone.now()) for tenant in tenants})
        # t12@x.xx gets no waiting request: the rules collection sends it up to the limit on a fresh demo set.
        limit_tenant = tenants[TENANTS - 1]
        for listing in listings:
            start = today - timedelta(days=random.randint(150, 180))
            while start < today + timedelta(days=120):
                nights = random.randint(2, 10)
                end = start + timedelta(days=nights)
                tenant = random.choice([t for t in tenants if not books_own_listing(t.pk, listing)])
                status = self.status_for(start, end, today)
                if status == BookingStatus.PENDING and not listing.is_active:
                    # A hidden listing keeps no waiting requests, as ListingService.reject_waiting_requests() leaves
                    # it; seed writes the outcome without its mails to the demo addresses.
                    status = BookingStatus.REJECTED
                elif status == BookingStatus.PENDING:
                    if tenant == limit_tenant or waiting[tenant.pk] >= MAX_PENDING_BOOKINGS - 1:
                        status = BookingStatus.CONFIRMED
                    else:
                        waiting[tenant.pk] += 1
                cancelled = status == BookingStatus.CANCELLED
                bookings.append(Booking(
                    listing=listing, tenant=tenant, start_date=start, end_date=end,
                    guests=random.randint(1, listing.max_guests),
                    status=status, price_per_night=listing.price,
                    # bulk_create does not call save(), so the cancellation time is set here
                    cancelled_at=timezone.now() if cancelled else None,
                    # about half of the cancellations get a reason; who cancelled is not stored here
                    cancellation_reason=random.choice(CANCELLATION_REASONS) if cancelled and random.random() < 0.5
                    else "",
                ))
                start = end + timedelta(days=random.randint(3, 25))
        # t1@x.xx, the tenant of the demo scenarios, gets two completed stays inside the review window, one of them
        # ended in its first half: create_reviews() leaves the latest one for a review written by hand, and the window
        # of that stay stays open for weeks after seed.
        recent = [b for b in bookings
                  if stay_is_over(b.end_date, today) and not review_window_closed(b.end_date, today)]
        fresh = random.choice([b for b in recent if b.end_date >= today - timedelta(days=REVIEW_WINDOW_DAYS // 2)])
        for booking in (fresh, random.choice([b for b in recent if b is not fresh])):
            booking.tenant, booking.status = tenants[0], BookingStatus.COMPLETED
            booking.cancelled_at, booking.cancellation_reason = None, ""
        Booking.objects.bulk_create(bookings)
        past = sum(stay_is_over(b.end_date, today) for b in bookings)
        self.stdout.write(self.style.SUCCESS(
            f"Bookings: {len(bookings)} created ({past} past, {len(bookings) - past} current or future)"))
        return bookings

    @staticmethod
    def status_for(start: date, end: date, today: date) -> str:
        """Pick a booking status by the dates: past, current and future bookings get different statuses."""
        # A stay is completed only once it is over, as Booking.clean() demands; expired: a request the landlord did
        # not answer before its check-in day.
        if stay_is_over(end, today):
            past = [BookingStatus.COMPLETED, BookingStatus.CANCELLED,  # guard: demo mix
                    BookingStatus.REJECTED, BookingStatus.EXPIRED]
            return random.choices(past, weights=[70, 12, 10, 8])[0]
        if start <= today:
            return BookingStatus.CONFIRMED
        future = [BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.CANCELLED]  # guard: demo mix
        return random.choices(future, weights=[50, 35, 15])[0]

    def create_reviews(self, bookings: list[Booking], tenant: User) -> None:
        """Review about 70% of the completed stays inside the review window; the latest stay of tenant stays without."""
        # A stay that ended earlier is past the window: such a review could not have been written.
        today = timezone.localdate()
        stays = [b for b in bookings
                 if b.status == BookingStatus.COMPLETED and not review_window_closed(b.end_date, today)]
        left, reviewed = sorted((b for b in stays if b.tenant == tenant), key=lambda b: b.end_date, reverse=True)[:2]
        reviews = []
        for booking in stays:
            if booking is reviewed or (booking is not left and random.random() < 0.7):
                rating = random.choices([5, 4, 3, 2, 1], weights=[45, 30, 13, 7, 5])[0]
                reviews.append(Review(booking=booking, rating=rating, comment=random.choice([*REVIEWS[rating], ""])))
        Review.objects.bulk_create(reviews)
        self.stdout.write(self.style.SUCCESS(f"Reviews: {len(reviews)} created"))

    def create_ai_ratings(self) -> None:
        """Rate every pair "address + owner" with reviews from the demo texts, without the model.

        computed_at is later than every review, so rate_listings leaves these ratings until a new review comes.
        """
        repository = ListingRatingRepository()
        now = timezone.now()
        ratings, summaries = [], []
        for address_id, owner_id in repository.pairs_to_rate(now):
            reviews = list(repository.reviews_of_pair(address_id, owner_id))
            # The stars from 1 to 5 on the scale of the model, from MIN_AI_SCORE to MAX_AI_SCORE.
            score = (Decimal(2 * sum(review.rating for review in reviews)) / len(reviews)).quantize(Decimal("0.1"))
            rating = ListingRating(address_id=address_id, owner_id=owner_id, score=score, model_name=DEMO_AI_MODEL,
                                   reviews_count=len(reviews), computed_at=now)
            ratings.append(rating)
            texts = self.ai_summaries(score, [review.comment for review in reviews])
            summaries += [ListingRatingSummary(rating=rating, language=language, text=text)
                          for language, text in texts.items()]
        ListingRating.objects.bulk_create(ratings)
        ListingRatingSummary.objects.bulk_create(summaries)
        self.stdout.write(self.style.SUCCESS(f"AI ratings: {len(ratings)} created from demo texts"))

    @staticmethod
    def ai_summaries(score: Decimal, comments: list[str]) -> dict[str, str]:
        """Write the summary of a demo rating in every language: the band of the score, then the most common points."""
        opening = next(texts for lowest, texts in SUMMARY_OPENINGS if score >= lowest)
        common = [comment for comment, _count in Counter(filter(None, comments)).most_common(3)]
        return {language: f"{opening[language]}: "
                          f"{'; '.join(REVIEW_POINTS[c][language] for c in common) or NO_COMMENTS[language]}."
                for language in opening}

    def create_history(self, listings: list[Listing], users: list[User]) -> None:
        """Create visits and searches of demo users as the API records them: not by the owner, one pair per person."""
        now = timezone.now()
        visits = []
        for listing in listings:
            # dict.fromkeys: a landlord who is a tenant too comes twice in users, but makes one pair
            visitors = [user for user in dict.fromkeys(users) if ListingVisit.counts(user, listing)]
            for user in random.sample(visitors, random.randint(0, len(visitors))):
                first = now - timedelta(days=random.randint(1, 60))
                visits.append(ListingVisit(listing=listing, user=user, first_viewed_at=first,
                                           last_viewed_at=first + (now - first) * random.random()))
        ListingVisit.objects.bulk_create(visits)
        searches = [SearchRecord(keyword=random.choice(KEYWORDS), user=random.choice(users)) for _ in range(SEARCHES)]
        SearchRecord.objects.bulk_create(searches)
        self.stdout.write(self.style.SUCCESS(f"Listing visits: {len(visits)}, search records: {len(searches)} created"))
