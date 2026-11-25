"""
Наполнение базы демо-данными (Faker, немецкая локаль).

    python manage.py seed          — добавить данные
    python manage.py seed --clear  — сначала удалить демо-данные, потом заполнить заново

Пароль демо-пользователей — из переменной SEED_USER_PASSWORD в .env (в коде паролей нет).
Логины: landlord1@example.com … landlord6@example.com, tenant1@example.com … tenant12@example.com.
Владельцы проверены (landlord_verified_at), кроме последнего: у него одно живое объявление, оно ждёт проверки
(фильтр «ждут проверки» в админке и скрытое объявление в API). По одному адресу — одно живое объявление.
--clear удаляет данные, поэтому при DEBUG=False (сервер) отказывается работать.
Суперпользователь не нужен и не трогается: --clear удаляет всех пользователей, кроме суперпользователей.
"""
import os
import random
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from faker import Faker

from apps.activity.models import ListingVisit, SearchRecord
from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.listings.choices import HousingType
from apps.listings.models import Address, City, District, Land, Listing
from apps.reviews.models import Review
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP

User = get_user_model()
fake = Faker("de_DE")

# Земли -> города -> районы (настоящие названия; у части городов районов в справочнике нет)
GERMANY = {
    "Bayern": {"München": ["Schwabing", "Maxvorstadt", "Sendling"], "Nürnberg": [], "Augsburg": []},
    "Berlin": {"Berlin": ["Mitte", "Kreuzberg", "Prenzlauer Berg"]},
    "Hamburg": {"Hamburg": ["Altona", "Eimsbüttel"]},
    "Hessen": {"Frankfurt am Main": ["Sachsenhausen", "Bornheim"], "Wiesbaden": []},
    "Nordrhein-Westfalen": {"Köln": ["Ehrenfeld", "Deutz"], "Düsseldorf": [], "Dortmund": []},
    "Baden-Württemberg": {"Stuttgart": [], "Heidelberg": [], "Freiburg im Breisgau": []},
    "Sachsen": {"Dresden": ["Neustadt", "Altstadt"], "Leipzig": []},
}
TYPE_TITLES = {
    HousingType.APARTMENT: "Wohnung",
    HousingType.HOUSE: "Haus",
    HousingType.STUDIO: "Studio",
    HousingType.ROOM: "WG-Zimmer",
}
ROOMS = {HousingType.APARTMENT: (1, 5), HousingType.HOUSE: (3, 8), HousingType.STUDIO: (1, 1),
         HousingType.ROOM: (1, 1)}
KEYWORDS = ["berlin", "münchen altbau", "balkon", "wg zimmer", "hamburg", "studio", "köln zentrum",
            "haus mit garten", "frankfurt", "leipzig", "dresden altstadt", "ruhig"]
LANDLORDS = 6
TENANTS = 12
BOTH_ROLES = 2  # первые арендодатели ещё и арендаторы: роль — группа, групп у пользователя может быть две
LISTINGS = 40
SEARCHES = 80


class Command(BaseCommand):
    help = "Fill the database with demo data (Faker de_DE)"

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Delete demo data before filling")

    @transaction.atomic  # упало посередине — в базе не останется половины данных
    def handle(self, *args, **options):
        if options["clear"] and not settings.DEBUG:
            # --clear стирает всех пользователей и объявления: на сервере (DEBUG=False) это потеря данных
            raise CommandError("--clear удаляет данные и запрещён при DEBUG=False (сервер). Запускайте его только на своём компьютере.")
        password = os.environ.get("SEED_USER_PASSWORD")
        if not password:
            raise CommandError("Set SEED_USER_PASSWORD in .env")
        if options["clear"]:
            self.clear()

        cities = self.create_places()
        landlords, tenants = self.create_users(password)
        listings = self.create_listings(cities, landlords)
        bookings = self.create_bookings(listings, tenants)
        self.create_reviews(bookings)
        self.create_history(listings, landlords + tenants)

    def clear(self):
        # Порядок: сначала то, что ссылается (PROTECT не даст удалить объявление с бронями).
        # Listing — через all_objects и hard_delete(): обычный delete() мягкий и оставил бы строки.
        ListingVisit.objects.all().delete()
        SearchRecord.objects.all().delete()
        Review.objects.all().delete()
        Booking.objects.all().delete()
        Listing.all_objects.all().hard_delete()
        Address.objects.all().delete()
        District.objects.all().delete()
        City.objects.all().delete()
        Land.objects.all().delete()
        User.objects.filter(is_superuser=False).delete()  # суперпользователя (если он есть) не трогаем
        self.stdout.write(self.style.WARNING("Old data deleted"))

    def create_places(self):
        # get_or_create: справочник при повторном запуске без --clear не дублируется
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

    def create_users(self, password):
        # Хеш пароля считается долго (PBKDF2) — считаем один раз и отдаём всем демо-пользователям
        password_hash = make_password(password)
        tenant_group = Group.objects.get(name=TENANT_GROUP)  # группы создала миграция users.0002
        landlord_group = Group.objects.get(name=LANDLORD_GROUP)

        def user(email, verified=False):
            # Отметка «владелец проверен» — только у проверенных арендодателей. У арендатора её нет:
            # иначе после become-landlord его объявления показались бы на сайте без проверки админом.
            obj, _ = User.objects.get_or_create(email=email.lower(), defaults={
                "first_name": fake.first_name(), "last_name": fake.last_name(), "password": password_hash,
                "landlord_verified_at": timezone.now() - timedelta(days=random.randint(1, 60)) if verified else None,
            })
            return obj

        # последний арендодатель не проверен: его объявление на сайте не видно, админ найдёт его фильтром
        landlords = [user(f"landlord{i}@example.com", verified=i < LANDLORDS) for i in range(1, LANDLORDS + 1)]
        tenants = [user(f"tenant{i}@example.com") for i in range(1, TENANTS + 1)]
        landlord_group.user_set.add(*landlords)
        tenant_group.user_set.add(*tenants, *landlords[:BOTH_ROLES])
        tenants += landlords[:BOTH_ROLES]
        self.stdout.write(self.style.SUCCESS(
            f"Users: {LANDLORDS} landlords ({LANDLORDS - 1} verified), {TENANTS} tenants, {BOTH_ROLES} in both groups "
            f"(password from SEED_USER_PASSWORD)"))
        return landlords, tenants

    def create_listings(self, cities, landlords):
        listings = []
        for n in range(LISTINGS):
            # по одному адресу — одно живое объявление: берём адрес, на котором ещё нет объявления
            while True:
                city = random.choice(cities)
                district = city.districts.order_by("?").first()  # None, если районов у города нет
                address, _ = Address.objects.get_or_create(
                    city=city, postal_code=fake.postcode(), street=fake.street_name(),
                    house_number=fake.building_number(), defaults={"district": district},
                )
                if not Listing.objects.filter(address=address).exists():
                    break
            housing_type = random.choice(HousingType.values)
            rooms = random.randint(*ROOMS[housing_type])
            listings.append(Listing.objects.create(
                owner=landlords[-1] if n == 0 else random.choice(landlords[:-1]),  # первое — у непроверенного
                address=address,
                title=f"{TYPE_TITLES[housing_type]} in {district or city}, {rooms} Zi.",
                description=fake.paragraph(nb_sentences=4),
                price=Decimal(random.randrange(3500, 25000, 50)) / 100,  # 35.00 … 249.50 EUR за ночь
                rooms=rooms,
                housing_type=housing_type,
                is_active=random.random() > 0.1,  # каждое десятое снято с показа
            ))
        self.stdout.write(self.style.SUCCESS(f"Listings: {len(listings)} created"))
        return listings

    def create_bookings(self, listings, tenants):
        # Брони одного объявления идут друг за другом и не пересекаются: от полугода назад до четырёх месяцев вперёд.
        # bulk_create не вызывает full_clean(), поэтому прошлые даты допустимы (правило «не в прошлом» — для новых).
        today = timezone.localdate()
        bookings = []
        for listing in listings:
            if listing.owner.landlord_verified_at is None:
                continue  # объявление непроверенного владельца на сайте не видно: броней и отзывов у него нет
            start = today - timedelta(days=random.randint(150, 180))
            while start < today + timedelta(days=120):
                nights = random.randint(2, 10)
                end = start + timedelta(days=nights)
                tenant = random.choice([t for t in tenants if t != listing.owner])
                bookings.append(Booking(
                    listing=listing, tenant=tenant, start_date=start, end_date=end,
                    status=self.status_for(start, end, today), total_price=listing.price * nights,
                ))
                start = end + timedelta(days=random.randint(3, 25))
        Booking.objects.bulk_create(bookings)
        past = sum(b.end_date <= today for b in bookings)
        self.stdout.write(self.style.SUCCESS(
            f"Bookings: {len(bookings)} created ({past} past, {len(bookings) - past} current or future)"))
        return bookings

    @staticmethod
    def status_for(start, end, today):
        if end <= today:
            return random.choices([BookingStatus.COMPLETED, BookingStatus.CANCELLED, BookingStatus.REJECTED],
                                  weights=[75, 15, 10])[0]
        if start <= today:
            return BookingStatus.CONFIRMED  # гость сейчас живёт
        return random.choices([BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.CANCELLED],
                              weights=[50, 35, 15])[0]

    def create_reviews(self, bookings):
        # Отзыв — только по завершённому проживанию, и не по каждому
        reviews = [
            Review(booking=b, rating=random.choices([5, 4, 3, 2, 1], weights=[45, 30, 13, 7, 5])[0],
                   comment=random.choice([fake.sentence(), fake.paragraph(nb_sentences=2), ""]))
            for b in bookings if b.status == BookingStatus.COMPLETED and random.random() < 0.7
        ]
        Review.objects.bulk_create(reviews)
        self.stdout.write(self.style.SUCCESS(f"Reviews: {len(reviews)} created"))

    def create_history(self, listings, users):
        # None — действие без входа (аноним)
        who = [*users, None, None, None]
        visits = [ListingVisit(listing=listing, user=random.choice(who))
                  for listing in listings for _ in range(random.randint(0, 30))]
        ListingVisit.objects.bulk_create(visits)
        searches = [SearchRecord(keyword=random.choice(KEYWORDS), user=random.choice(who)) for _ in range(SEARCHES)]
        SearchRecord.objects.bulk_create(searches)
        self.stdout.write(self.style.SUCCESS(f"Listing visits: {len(visits)}, search records: {len(searches)} created"))