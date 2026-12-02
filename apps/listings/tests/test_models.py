"""Tests of the listings models: place dictionary, address and listing."""

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.common.tests.factories import create_address, create_listing, create_user
from apps.listings.models import Address, City, District, Land, Listing
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User


class PlaceTests(TestCase):
    """Uniqueness of places and addresses, apartment in the address, district and postal code checks."""

    def test_city_name_unique_within_land(self) -> None:
        """One city name may repeat in different lands, but not within one."""
        bayern = Land.objects.create(name="Bayern")
        City.objects.create(land=bayern, name="Neustadt")
        City.objects.create(land=Land.objects.create(name="Hessen"), name="Neustadt")
        with self.assertRaises(IntegrityError), transaction.atomic():
            City.objects.create(land=bayern, name="Neustadt")

    def test_same_address_twice_rejected(self) -> None:
        """The database refuses a second identical address."""
        create_address(house_number="5")
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_address(house_number="5")

    def test_same_address_in_other_case_rejected(self) -> None:
        """An address that differs only in letter case is the same address."""
        create_address(street="Torstraße", house_number="5a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_address(street="torstraße", house_number="5A")

    def test_flats_of_one_house_are_different_addresses(self) -> None:
        """Two apartments of one house are two different addresses."""
        create_address(house_number="7", apartment="1")
        create_address(house_number="7", apartment="2")
        self.assertEqual(Address.objects.filter(house_number="7").count(), 2)

    def test_same_flat_in_other_case_rejected(self) -> None:
        """The apartment number is compared case-insensitively."""
        create_address(house_number="7", apartment="3a")
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_address(house_number="7", apartment="3A")

    def test_address_str_shows_flat_only_when_set(self) -> None:
        """The address string shows the apartment only when it is set."""
        self.assertEqual(str(create_address(house_number="9", apartment="4")), "Torstraße 9, apt. 4, 10119 Berlin")
        self.assertEqual(str(create_address(house_number="9")), "Torstraße 9, 10119 Berlin")

    def test_address_without_flat_is_valid(self) -> None:
        """An address without an apartment (the whole house) passes the full check."""
        address = create_address(house_number="7")
        address.full_clean()
        self.assertEqual(address.apartment, "")

    def test_district_must_belong_to_address_city(self) -> None:
        """A district of another city is rejected with an error on the district field."""
        land = Land.objects.create(name="Bayern")
        munich = City.objects.create(land=land, name="München")
        nuremberg = City.objects.create(land=land, name="Nürnberg")
        address = Address(street="Hauptstraße", house_number="1", postal_code="90402", city=nuremberg,
                          district=District.objects.create(city=munich, name="Schwabing"))
        with self.assertRaises(ValidationError) as ctx:
            address.full_clean()
        self.assertIn("district", ctx.exception.message_dict)

    def test_postal_code_must_have_5_digits(self) -> None:
        """A postal code that is not five digits is rejected with an error on the postal_code field."""
        address = Address(street="Hauptstraße", house_number="1", postal_code="8080",
                          city=City.objects.create(land=Land.objects.create(name="Bayern"), name="München"))
        with self.assertRaises(ValidationError) as ctx:
            address.full_clean()
        self.assertIn("postal_code", ctx.exception.message_dict)

    def test_database_refuses_wrong_address_past_the_model(self) -> None:
        """A postal code of another length, an empty street or house number fail in the database without the model."""
        address = create_address()
        for fields in ({"postal_code": "8080"}, {"street": ""}, {"house_number": ""}):
            with self.subTest(**fields), self.assertRaises(IntegrityError), transaction.atomic():
                Address.objects.filter(pk=address.pk).update(**fields)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Address.objects.bulk_create([Address(street="", house_number="1", postal_code="10119", city=address.city)])

    def test_text_limits_count_characters_not_bytes(self) -> None:
        """Cyrillic letters up to the limit fit and come back unchanged; one more fails the full check on the field."""
        address = create_address()
        for field, limit in (("street", 150), ("house_number", 10), ("apartment", 20)):
            with self.subTest(field=field):
                setattr(address, field, "ж" * limit)
                address.full_clean()
                address.save()
                address.refresh_from_db()
                self.assertEqual(getattr(address, field), "ж" * limit)
                setattr(address, field, "ж" * (limit + 1))
                with self.assertRaises(ValidationError) as ctx:
                    address.full_clean()
                self.assertEqual(set(ctx.exception.message_dict), {field})
                address.refresh_from_db()

    def test_place_names_count_characters_not_bytes(self) -> None:
        """A land, city and district name of 100 Cyrillic letters fits and comes back unchanged; 101 fails on name."""
        city = create_address().city
        for place in (city.land, city, District.objects.create(city=city, name="Mitte")):
            with self.subTest(model=type(place).__name__):
                place.name = "ж" * 100
                place.full_clean()
                place.save()
                place.refresh_from_db()
                self.assertEqual(place.name, "ж" * 100)
                place.name = "ж" * 101
                with self.assertRaises(ValidationError) as ctx:
                    place.full_clean()
                self.assertEqual(set(ctx.exception.message_dict), {"name"})

    def test_land_with_cities_is_protected(self) -> None:
        """A land that has cities cannot be deleted."""
        land = Land.objects.create(name="Bayern")
        City.objects.create(land=land, name="München")
        with self.assertRaises(ProtectedError):
            land.delete()


class ListingConstraintTests(TestCase):
    """Listing constraints: price, rooms, guests, housing type, description length, one live listing per address."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a landlord who owns the listings in these tests."""
        cls.owner = create_user("owner@example.com", LANDLORD_GROUP)

    def assert_rejected_by_db(self, **fields: Any) -> None:
        """Check that the database refuses a listing with these fields."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_listing(owner=self.owner, **fields)

    def test_price_must_be_positive(self) -> None:
        """The database refuses a zero and a negative price."""
        self.assert_rejected_by_db(title="zero", price=0)
        self.assert_rejected_by_db(title="negative", price=-5)

    def test_rooms_between_1_and_20(self) -> None:
        """Rooms from 1 to 20: the bounds pass, values beyond them do not."""
        self.assert_rejected_by_db(title="no rooms", rooms=0)
        self.assert_rejected_by_db(title="21 rooms", rooms=21)
        create_listing(owner=self.owner, title="one", rooms=1)
        create_listing(owner=self.owner, title="twenty", rooms=20)

    def test_max_guests_between_1_and_20(self) -> None:
        """Guests from 1 to 20, 2 by default."""
        self.assert_rejected_by_db(title="no guests", max_guests=0)
        self.assert_rejected_by_db(title="21 guests", max_guests=21)
        create_listing(owner=self.owner, title="one", max_guests=1)
        create_listing(owner=self.owner, title="twenty", max_guests=20)
        self.assertEqual(create_listing(owner=self.owner, title="default").max_guests, 2)

    def test_unknown_housing_type_rejected(self) -> None:
        """The database refuses a housing type that is not in the list."""
        self.assert_rejected_by_db(title="castle", housing_type="castle")

    def test_description_over_limit_fails_full_clean(self) -> None:
        """A description of DESCRIPTION_MAX_LENGTH characters passes the full check, one more fails on description."""
        listing = Listing(owner=self.owner, address=create_address(), title="t", description="x" * 5000,
                          price=80, rooms=2, housing_type="apartment")
        listing.full_clean()
        listing.description += "x"
        with self.assertRaises(ValidationError) as ctx:
            listing.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"description"})

    def test_description_over_limit_rejected_by_db(self) -> None:
        """The database refuses a description over the limit even when it is written with raw SQL."""
        create_listing(owner=self.owner)
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("UPDATE listings SET description = %s", ["x" * 5001])

    def test_text_limits_count_characters_not_bytes(self) -> None:
        """Cyrillic letters up to the limit pass the model and the CHECK; one more is refused by both."""
        listing = create_listing(owner=self.owner)
        for field, limit in (("title", 200), ("description", 5000)):
            with self.subTest(field=field):
                setattr(listing, field, "ж" * limit)
                listing.full_clean()
                listing.save()
                listing.refresh_from_db()
                self.assertEqual(getattr(listing, field), "ж" * limit)
                setattr(listing, field, "ж" * (limit + 1))
                with self.assertRaises(ValidationError) as ctx:
                    listing.full_clean()
                self.assertEqual(set(ctx.exception.message_dict), {field})
                listing.refresh_from_db()
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("UPDATE listings SET description = %s", ["ж" * 5001])

    def test_second_live_listing_at_same_address_rejected(self) -> None:
        """One address can have only one live listing, even from another owner."""
        address = create_address()
        create_listing(owner=self.owner, address=address)
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_listing(owner=create_user("other@example.com", LANDLORD_GROUP), address=address,
                           title="Another title")
        self.assertEqual(Listing.objects.count(), 1)

    def test_second_live_listing_at_address_has_readable_message(self) -> None:
        """The model constraint check explains the refusal with a readable text."""
        address = create_address()
        create_listing(owner=self.owner, address=address)
        second = Listing(owner=create_user("other@example.com", LANDLORD_GROUP), address=address, title="Altbau",
                         description="Hell", price=80, rooms=2, housing_type="apartment")
        with self.assertRaises(ValidationError) as ctx:
            second.validate_constraints()
        self.assertEqual(ctx.exception.messages, ["A live listing at this address already exists"])

    def test_same_owner_cannot_list_address_twice(self) -> None:
        """The same owner cannot open a second live listing at the address either."""
        address = create_address()
        create_listing(owner=self.owner, address=address)
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_listing(owner=self.owner, address=address)

    def test_address_free_again_after_soft_delete(self) -> None:
        """After the listing is softly deleted the address is free again."""
        address = create_address()
        create_listing(owner=self.owner, address=address).delete()
        create_listing(owner=create_user("buyer@example.com", LANDLORD_GROUP), address=address)
        self.assertEqual((Listing.objects.count(), Listing.all_objects.count()), (1, 2))

    def test_two_deleted_listings_at_same_address_allowed(self) -> None:
        """One address may have any number of deleted listings."""
        address = create_address()
        create_listing(owner=self.owner, address=address).delete()
        create_listing(owner=self.owner, address=address).delete()
        self.assertEqual(Listing.all_objects.count(), 2)

    def test_restore_rejected_while_address_is_taken(self) -> None:
        """A deleted listing cannot come back while another live one holds the address."""
        address = create_address()
        old = create_listing(owner=self.owner, address=address)
        old.delete()
        create_listing(owner=create_user("buyer@example.com", LANDLORD_GROUP), address=address)
        with self.assertRaises(IntegrityError), transaction.atomic():
            old.restore()
        self.assertIsNotNone(Listing.all_objects.get(pk=old.pk).deleted_at)

    def test_rooms_of_one_house_are_different_addresses(self) -> None:
        """Different house numbers are different addresses, and each has its own listing."""
        create_listing(owner=self.owner, address=create_address(house_number="13a"))
        create_listing(owner=self.owner, address=create_address(house_number="13b"))
        self.assertEqual(Listing.objects.count(), 2)

    def test_full_clean_reports_field_errors(self) -> None:
        """Field validators name every wrong field before the database is reached."""
        listing = Listing(owner=self.owner, address=create_address(), title="t", description="d",
                          price=0, rooms=21, housing_type="castle")
        with self.assertRaises(ValidationError) as ctx:
            listing.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"price", "rooms", "housing_type"})

    def test_address_with_listing_is_protected(self) -> None:
        """An address that has a listing cannot be deleted."""
        address = create_address()
        create_listing(owner=self.owner, address=address)
        with self.assertRaises(ProtectedError):
            address.delete()

    def test_search_indexes_start_with_is_active(self) -> None:
        """The three search indexes in the database start with is_active: only active listings are searched."""
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(cursor, "listings")
        self.assertEqual(constraints["listing_price_rooms_idx"]["columns"], ["is_active", "price", "rooms"])
        self.assertEqual(constraints["listing_type_price_idx"]["columns"], ["is_active", "housing_type", "price"])
        self.assertEqual(constraints["listing_created_idx"]["columns"], ["is_active", "created_at"])


class ListingSoftDeleteTests(TestCase):
    """Soft delete of a listing: two managers, restore, real deletion."""

    def test_delete_hides_listing_but_keeps_row(self) -> None:
        """After delete() the listing is gone from objects, but the row stays in the table."""
        listing = create_listing()
        listing.delete()
        self.assertIsNotNone(listing.deleted_at)
        self.assertFalse(Listing.objects.filter(pk=listing.pk).exists())
        self.assertTrue(Listing.all_objects.filter(pk=listing.pk).exists())

    def test_queryset_delete_is_soft(self) -> None:
        """Deleting a queryset is soft too."""
        create_listing()
        Listing.objects.all().delete()
        self.assertEqual((Listing.objects.count(), Listing.all_objects.count()), (0, 1))

    def test_restore_returns_listing(self) -> None:
        """restore() brings the listing back to the regular list."""
        listing = create_listing()
        listing.delete()
        listing.restore()
        self.assertTrue(Listing.objects.filter(pk=listing.pk).exists())

    def test_hard_delete_removes_row(self) -> None:
        """hard_delete() erases the row from the table."""
        listing = create_listing()
        listing.hard_delete()
        self.assertFalse(Listing.all_objects.exists())

    def test_is_deleted_follows_deleted_at(self) -> None:
        """The is_deleted property is true only while the listing has a deletion date."""
        listing = create_listing()
        self.assertFalse(listing.is_deleted)
        listing.delete()
        self.assertTrue(listing.is_deleted)
        listing.restore()
        self.assertFalse(listing.is_deleted)


class ListingRoleTests(TestCase):
    """Role in clean(): only a user with the landlord permission runs a listing."""

    def listing(self, owner: User) -> Listing:
        """Build an unsaved listing of this owner."""
        return Listing(owner=owner, address=create_address(), title="Altbau", description="Hell", price=80,
                       rooms=2, housing_type="apartment")

    def test_landlord_can_own_listing(self) -> None:
        """A landlord passes the full check."""
        self.listing(create_user("landlord@example.com", LANDLORD_GROUP)).full_clean()

    def test_tenant_cannot_own_listing(self) -> None:
        """A tenant without the landlord permission is an error on the owner field."""
        with self.assertRaises(ValidationError) as ctx:
            self.listing(create_user("tenant@example.com", TENANT_GROUP)).full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"owner"})

    def test_user_without_role_cannot_own_listing(self) -> None:
        """A user without groups cannot own a listing either."""
        with self.assertRaises(ValidationError) as ctx:
            self.listing(create_user("nobody@example.com")).full_clean()
        self.assertIn("owner", ctx.exception.message_dict)

    def test_superuser_can_own_listing(self) -> None:
        """A superuser passes the check: they have every permission."""
        admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin",
                                                          last_name="User")
        self.listing(admin).full_clean()

    def test_role_checked_only_for_new_listing(self) -> None:
        """A saved listing stays valid even when its owner has lost the role."""
        listing = create_listing()
        listing.owner.groups.clear()
        Listing.objects.get(pk=listing.pk).full_clean()

    def test_new_owner_of_saved_listing_is_checked(self) -> None:
        """A saved listing given to a tenant is an error on owner; given to another landlord it passes."""
        listing = Listing.objects.get(pk=create_listing().pk)
        listing.owner = create_user("tenant@example.com", TENANT_GROUP)
        with self.assertRaises(ValidationError) as ctx:
            listing.full_clean()
        self.assertEqual(set(ctx.exception.message_dict), {"owner"})
        listing.owner = create_user("landlord2@example.com", LANDLORD_GROUP)
        listing.full_clean()

    def test_clean_without_owner_does_not_fail(self) -> None:
        """A listing without an owner passes clean(): the error about owner comes from the field check."""
        Listing(title="t").clean()
