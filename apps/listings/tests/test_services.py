"""Tests of the catalog layers without HTTP: what the repository selects and what the services do with it."""

import uuid
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone

from apps.common.tests.factories import create_listing, create_user
from apps.listings.errors import AddressTakenError, ListingNotFoundError
from apps.listings.models import Address, City, Land, Listing
from apps.listings.repositories import ListingRepository, LocationRepository
from apps.listings.services import ListingService, LocationService
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP


class ListingRepositoryTests(TestCase):
    """Public listings: active, not deleted, of an active landlord the admin has verified; the newest first."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a verified and an unverified landlord and one listing of every kind."""
        verified = create_user("verified@example.com", LANDLORD_GROUP, landlord_verified_at=timezone.now())
        unverified = create_user("unverified@example.com", LANDLORD_GROUP)
        cls.older = create_listing(owner=verified, title="Older")
        cls.newer = create_listing(owner=verified, title="Newer")
        cls.hidden = create_listing(owner=verified, title="Hidden", is_active=False)
        cls.deleted = create_listing(owner=verified, title="Deleted")
        cls.deleted.delete()
        cls.unverified = create_listing(owner=unverified, title="Unverified")

    def test_public_listings_are_visible_ones_newest_first(self) -> None:
        """Hidden, deleted and unverified-owner listings are left out; the order is by creation, newest first."""
        self.assertEqual(list(ListingRepository().public_listings()), [self.newer, self.older])

    def test_get_public_listing_returns_none_for_invisible(self) -> None:
        """A listing that is not public, and an unknown pk, give None: what to do then is the service's choice."""
        repository = ListingRepository()
        self.assertEqual(repository.get_public_listing(self.older.pk), self.older)
        for listing_id in (self.hidden.pk, self.deleted.pk, self.unverified.pk, uuid.uuid4()):
            with self.subTest(listing_id=listing_id):
                self.assertIsNone(repository.get_public_listing(listing_id))

    def test_owner_turned_off_or_without_landlord_role_is_hidden(self) -> None:
        """A verified owner the admin has turned off, or who is no longer in the landlord group, is not public."""
        now = timezone.now()
        turned_off = create_user("off@example.com", LANDLORD_GROUP, landlord_verified_at=now, is_active=False)
        no_role = create_user("norole@example.com", TENANT_GROUP, landlord_verified_at=now)
        repository = ListingRepository()
        for owner in (turned_off, no_role):
            listing = create_listing(owner=owner, title=owner.email)
            with self.subTest(owner=owner.email):
                self.assertNotIn(listing, repository.public_listings())
                self.assertIsNone(repository.get_public_listing(listing.pk))

    def test_superuser_without_roles_is_public(self) -> None:
        """A verified superuser outside the role groups lists their listings like a landlord."""
        superuser = create_user("root@example.com", landlord_verified_at=timezone.now(), is_superuser=True)
        listing = create_listing(owner=superuser)
        self.assertEqual(ListingRepository().get_public_listing(listing.pk), listing)

    def test_owner_in_two_groups_gives_one_row(self) -> None:
        """An owner in both role groups, a superuser too, gives one row per listing, not one per group."""
        now = timezone.now()
        landlord = create_user("both@example.com", TENANT_GROUP, LANDLORD_GROUP, landlord_verified_at=now)
        superuser = create_user("root@example.com", TENANT_GROUP, LANDLORD_GROUP, landlord_verified_at=now,
                                is_superuser=True)
        listings = [create_listing(owner=landlord), create_listing(owner=superuser)]
        public = list(ListingRepository().public_listings())
        for listing in listings:
            with self.subTest(owner=listing.owner.email):
                self.assertEqual(public.count(listing), 1)
    def test_visible_listing_adds_own_live_ones(self) -> None:
        """The owner also sees their hidden listing; another user and an anonymous one only public; deleted - nobody."""
        repository = ListingRepository()
        owner, stranger = self.older.owner, create_user("stranger@example.com")
        table = [
            (owner, self.hidden, self.hidden), (owner, self.deleted, None), (owner, self.newer, self.newer),
            (stranger, self.hidden, None), (stranger, self.newer, self.newer), (None, self.hidden, None),
            (self.unverified.owner, self.unverified, self.unverified), (stranger, self.unverified, None),
        ]
        for user, listing, expected in table:
            with self.subTest(user=user and user.email, listing=listing.title):
                self.assertEqual(repository.visible_listing(listing.pk, user), expected)

    def test_owner_listings_are_live_ones_newest_first(self) -> None:
        """All live listings of the owner, hidden too; deleted ones are left out."""
        owner = self.older.owner
        self.assertEqual(list(ListingRepository().owner_listings(owner)), [self.hidden, self.newer, self.older])

    def test_owner_listings_with_equal_creation_time_end_with_pk(self) -> None:
        """Listings created at the same moment come by pk: the pages of the owner's list do not overlap."""
        owner = create_user("pair@example.com", LANDLORD_GROUP)
        late, early = uuid.UUID(int=2), uuid.UUID(int=1)
        create_listing(owner=owner, id=late)
        create_listing(owner=owner, id=early)
        Listing.objects.filter(owner=owner).update(created_at=timezone.now())
        self.assertEqual([listing.pk for listing in ListingRepository().owner_listings(owner)], [early, late])

    def test_most_viewed_with_equal_counts_end_with_pk(self) -> None:
        """Listings with the same visits and creation time come by pk: the popular list keeps one order."""
        late, early = uuid.UUID(int=2), uuid.UUID(int=1)
        create_listing(owner=self.older.owner, id=late)
        create_listing(owner=self.older.owner, id=early)
        Listing.objects.update(created_at=timezone.now())
        self.assertEqual([listing.pk for listing in ListingRepository().most_viewed(2)], [early, late])

    def test_find_address_compares_like_unique_constraint(self) -> None:
        """Street, house and apartment in other letter case are the same address; another postal code is not."""
        address = self.older.address
        data = {"city": address.city, "postal_code": address.postal_code, "street": address.street.lower(),
                "house_number": address.house_number, "apartment": ""}
        repository = ListingRepository()
        self.assertEqual(repository.find_address(data), address)
        self.assertIsNone(repository.find_address({**data, "postal_code": "99999"}))
        self.assertIsNone(repository.find_address({**data, "apartment": "3"}))


class LocationRepositoryTests(TestCase):
    """Lands and cities, cities filtered by land."""

    def test_cities_of_one_land(self) -> None:
        """With a land only its cities come back; without it all cities."""
        bayern, berlin_land = Land.objects.create(name="Bayern"), Land.objects.create(name="Berlin")
        munich = City.objects.create(name="München", land=bayern)
        berlin = City.objects.create(name="Berlin", land=berlin_land)
        repository = LocationRepository()
        self.assertEqual(list(repository.cities(bayern.pk)), [munich])
        self.assertEqual(list(repository.cities()), [berlin, munich])
        self.assertEqual(list(repository.cities(uuid.uuid4())), [])


class ListingServiceTests(TestCase):
    """The service with a substituted repository: no database is needed to check its rules."""

    def test_missing_listing_raises_domain_error(self) -> None:
        """The repository found nothing: the service raises ListingNotFoundError, which the handler turns into 404."""
        repository = mock.Mock(spec=ListingRepository)
        repository.visible_listing.return_value = None
        listing_id = uuid.uuid4()
        with self.assertRaises(ListingNotFoundError) as caught:
            ListingService(repository).get_listing(listing_id)
        repository.visible_listing.assert_called_once_with(listing_id, None)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (404, "listing_not_found"))

    def test_found_listing_and_list_come_from_repository(self) -> None:
        """What the repository returns, the service passes on unchanged."""
        repository = mock.Mock(spec=ListingRepository)
        listing_id, user = uuid.uuid4(), mock.Mock()
        self.assertIs(ListingService(repository).get_listing(listing_id, user), repository.visible_listing.return_value)
        repository.visible_listing.assert_called_once_with(listing_id, user)
        self.assertIs(ListingService(repository).list_listings(), repository.catalog.return_value)

    def test_real_repository_by_default(self) -> None:
        """Without an argument the service works with the real repository."""
        self.assertIsInstance(ListingService().repository, ListingRepository)


class RaceRepository(ListingRepository):
    """A repository that never sees a live listing at the address: as if another request saved it a moment later."""

    def live_listing_exists_at(self, address: Address) -> bool:
        """Always answer no: the check before the write misses the listing of the parallel request."""
        return False


class ListingWriteServiceTests(TestCase):
    """Creating a listing: the unique index of the database decides a race of two listings for one address."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a verified landlord with a live listing; the data of a second listing at the same address."""
        cls.landlord = create_user("verified@example.com", LANDLORD_GROUP, landlord_verified_at=timezone.now())
        cls.listing = create_listing(owner=cls.landlord)
        address = cls.listing.address
        cls.data = {"title": "Zweite", "description": "Hell", "price": 70, "rooms": 1, "housing_type": "studio",
                    "address": {"city": address.city, "street": address.street, "house_number": address.house_number,
                                "postal_code": address.postal_code}}

    def test_race_for_one_address_is_address_taken(self) -> None:
        """The check missed the parallel listing, the unique index stopped the write: AddressTakenError, 409."""
        with self.assertRaises(AddressTakenError) as caught:
            ListingService(RaceRepository()).create_listing(self.landlord, self.data)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (409, "address_taken"))
        self.assertEqual(Listing.objects.count(), 1)

    def test_other_database_error_stays_itself(self) -> None:
        """An IntegrityError that is not about the address is not turned into 409."""
        repository = RaceRepository()
        error = IntegrityError("CHECK constraint failed: listing_price_positive")
        with mock.patch.object(repository, "create", side_effect=error), self.assertRaises(IntegrityError):
            ListingService(repository).create_listing(self.landlord, {**self.data, "address": {
                **self.data["address"], "house_number": "999"}})

    def test_found_address_is_not_created_again(self) -> None:
        """A free address that already exists is reused: no second address row."""
        self.listing.delete()
        listing = ListingService().create_listing(self.landlord, self.data)
        self.assertEqual((listing.address, Address.objects.count()), (self.listing.address, 1))


class LocationServiceTests(TestCase):
    """The location service passes the land filter to its repository."""

    def test_land_filter_goes_to_repository(self) -> None:
        """list_cities asks the repository for the cities of that land; list_lands for all lands."""
        repository = mock.Mock(spec=LocationRepository)
        service = LocationService(repository)
        land_id = uuid.uuid4()
        self.assertIs(service.list_cities(land_id), repository.cities.return_value)
        repository.cities.assert_called_once_with(land_id)
        self.assertIs(service.list_lands(), repository.lands.return_value)
        self.assertIsInstance(LocationService().repository, LocationRepository)
