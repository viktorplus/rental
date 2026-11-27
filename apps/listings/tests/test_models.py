from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.common.tests.factories import create_address, create_listing, create_user
from apps.listings.models import Address, City, District, Land, Listing


class ListingConstraintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = create_user("owner@example.com")

    def assert_rejected_by_db(self, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_listing(owner=self.owner, **fields)

    def test_price_must_be_positive(self):
        self.assert_rejected_by_db(title="zero", price=0)
        self.assert_rejected_by_db(title="negative", price=-5)

    def test_rooms_between_1_and_20(self):
        self.assert_rejected_by_db(title="no rooms", rooms=0)
        self.assert_rejected_by_db(title="21 rooms", rooms=21)
        create_listing(owner=self.owner, title="one", rooms=1)
        create_listing(owner=self.owner, title="twenty", rooms=20)

    def test_max_guests_between_1_and_20(self):
        self.assert_rejected_by_db(title="no guests", max_guests=0)
        self.assert_rejected_by_db(title="21 guests", max_guests=21)
        create_listing(owner=self.owner, title="one", max_guests=1)
        create_listing(owner=self.owner, title="twenty", max_guests=20)
        self.assertEqual(create_listing(owner=self.owner, title="default").max_guests, 2)

    def test_unknown_housing_type_rejected(self):
        self.assert_rejected_by_db(title="castle", housing_type="castle")

    def test_second_live_listing_at_same_address_rejected(self):
        address = create_address()
        create_listing(owner=self.owner, address=address)
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_listing(owner=create_user("other@example.com"), address=address, title="Другой заголовок")
        self.assertEqual(Listing.objects.count(), 1)

    def test_second_live_listing_at_address_has_readable_message(self):
        address = create_address()
        create_listing(owner=self.owner, address=address)
        second = Listing(owner=create_user("other@example.com"), address=address, title="Altbau", description="Hell",
                         price=80, rooms=2, housing_type="apartment")
        with self.assertRaises(ValidationError) as ctx:
            second.validate_constraints()
        self.assertEqual(ctx.exception.messages, ["A live listing at this address already exists"])

    def test_same_owner_cannot_list_address_twice(self):
        address = create_address()
        create_listing(owner=self.owner, address=address)
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_listing(owner=self.owner, address=address)

    def test_address_free_again_after_soft_delete(self):
        address = create_address()
        create_listing(owner=self.owner, address=address).delete()
        create_listing(owner=create_user("buyer@example.com"), address=address)
        self.assertEqual((Listing.objects.count(), Listing.all_objects.count()), (1, 2))

    def test_two_deleted_listings_at_same_address_allowed(self):
        address = create_address()
        create_listing(owner=self.owner, address=address).delete()
        create_listing(owner=self.owner, address=address).delete()
        self.assertEqual(Listing.all_objects.count(), 2)

    def test_restore_rejected_while_address_is_taken(self):
        address = create_address()
        old = create_listing(owner=self.owner, address=address)
        old.delete()
        create_listing(owner=create_user("buyer@example.com"), address=address)
        with self.assertRaises(IntegrityError), transaction.atomic():
            old.restore()
        self.assertIsNotNone(Listing.all_objects.get(pk=old.pk).deleted_at)

    def test_rooms_of_one_house_are_different_addresses(self):
        create_listing(owner=self.owner, address=create_address(house_number="13а"))
        create_listing(owner=self.owner, address=create_address(house_number="13б"))
        self.assertEqual(Listing.objects.count(), 2)

    def test_full_clean_reports_field_errors(self):
        listing = Listing(owner=self.owner, address=create_address(), title="t", description="d",
                          price=0, rooms=21, housing_type="castle")
        with self.assertRaises(ValidationError) as ctx:
            listing.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"price", "rooms", "housing_type"})

    def test_address_with_listing_is_protected(self):
        address = create_address()
        create_listing(owner=self.owner, address=address)
        with self.assertRaises(ProtectedError):
            address.delete()


class ListingSoftDeleteTests(TestCase):
    def test_delete_hides_listing_but_keeps_row(self):
        listing = create_listing()
        listing.delete()
        self.assertIsNotNone(listing.deleted_at)
        self.assertFalse(Listing.objects.filter(pk=listing.pk).exists())
        self.assertTrue(Listing.all_objects.filter(pk=listing.pk).exists())

    def test_queryset_delete_is_soft(self):
        create_listing()
        Listing.objects.all().delete()
        self.assertEqual((Listing.objects.count(), Listing.all_objects.count()), (0, 1))

    def test_restore_returns_listing(self):
        listing = create_listing()
        listing.delete()
        listing.restore()
        self.assertTrue(Listing.objects.filter(pk=listing.pk).exists())

    def test_hard_delete_removes_row(self):
        listing = create_listing()
        listing.hard_delete()
        self.assertFalse(Listing.all_objects.exists())


class PlaceTests(TestCase):
    def test_city_name_unique_within_land(self):
        bayern = Land.objects.create(name="Bayern")
        City.objects.create(land=bayern, name="Neustadt")
        City.objects.create(land=Land.objects.create(name="Hessen"), name="Neustadt")
        with self.assertRaises(IntegrityError), transaction.atomic():
            City.objects.create(land=bayern, name="Neustadt")

    def test_same_address_twice_rejected(self):
        create_address(house_number="5")
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_address(house_number="5")

    def test_same_address_in_other_case_rejected(self):
        create_address(street="Torstraße", house_number="5a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_address(street="torstraße", house_number="5A")

    def test_flats_of_one_house_are_different_addresses(self):
        create_address(house_number="7", apartment="1")
        create_address(house_number="7", apartment="2")
        self.assertEqual(Address.objects.filter(house_number="7").count(), 2)

    def test_same_flat_in_other_case_rejected(self):
        create_address(house_number="7", apartment="3a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_address(house_number="7", apartment="3A")

    def test_address_without_flat_is_valid(self):
        address = create_address(house_number="7")
        address.full_clean()
        self.assertEqual(address.apartment, "")

    def test_district_must_belong_to_address_city(self):
        land = Land.objects.create(name="Bayern")
        munich = City.objects.create(land=land, name="München")
        nuremberg = City.objects.create(land=land, name="Nürnberg")
        address = Address(street="Hauptstraße", house_number="1", postal_code="90402", city=nuremberg,
                          district=District.objects.create(city=munich, name="Schwabing"))
        with self.assertRaises(ValidationError) as ctx:
            address.full_clean()
        self.assertIn("district", ctx.exception.message_dict)

    def test_postal_code_must_have_5_digits(self):
        address = Address(street="Hauptstraße", house_number="1", postal_code="8080",
                          city=City.objects.create(land=Land.objects.create(name="Bayern"), name="München"))
        with self.assertRaises(ValidationError) as ctx:
            address.full_clean()
        self.assertIn("postal_code", ctx.exception.message_dict)

    def test_land_with_cities_is_protected(self):
        land = Land.objects.create(name="Bayern")
        City.objects.create(land=land, name="München")
        with self.assertRaises(ProtectedError):
            land.delete()
