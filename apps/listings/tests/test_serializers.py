from django.test import TestCase

from apps.common.tests.factories import create_address, create_listing
from apps.listings.models import City, District, Land
from apps.listings.serializers import (
    AddressWriteSerializer,
    CitySerializer,
    ListingCreateSerializer,
    ListingSerializer,
    ListingUpdateSerializer,
)


class LocationSerializerTests(TestCase):
    def test_city_has_land_name_and_nested_districts(self):
        land = Land.objects.create(name="Bayern")
        city = City.objects.create(land=land, name="München")
        District.objects.create(city=city, name="Schwabing")
        data = CitySerializer(city).data
        self.assertEqual(data["land_name"], "Bayern")
        self.assertEqual([district["name"] for district in data["districts"]], ["Schwabing"])


class AddressWriteSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.address = create_address(street="Torstraße", house_number="7")
        cls.city = cls.address.city

    def payload(self, **fields):
        return {"city": self.city.id, "street": "Torstraße", "house_number": "8", "postal_code": "10119", **fields}

    def test_district_of_another_city_is_rejected(self):
        other_city = City.objects.create(land=self.city.land, name="Potsdam")
        district = District.objects.create(city=other_city, name="Babelsberg")
        serializer = AddressWriteSerializer(data=self.payload(district=district.id))
        self.assertFalse(serializer.is_valid())
        self.assertIn("district", serializer.errors)

    def test_existing_address_is_valid(self):
        data = self.payload(house_number="7")
        self.assertTrue(AddressWriteSerializer(data=data).is_valid())

    def test_apartment_is_optional(self):
        serializer = AddressWriteSerializer(data=self.payload(apartment="12"))
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["apartment"], "12")


class ListingWriteSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.address = create_address()

    def payload(self, **fields):
        return {"title": "Altbau", "description": "Hell", "price": "80.00", "rooms": 2, "max_guests": 4,
                "housing_type": "apartment", **fields}

    def create_payload(self, **fields):
        address = {"city": self.address.city_id, "street": "Torstraße", "house_number": "99", "postal_code": "10119"}
        return self.payload(address=address, **fields)

    def test_create_with_address_is_valid(self):
        serializer = ListingCreateSerializer(data=self.create_payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_price_zero_is_rejected(self):
        serializer = ListingCreateSerializer(data=self.create_payload(price="0"))
        self.assertFalse(serializer.is_valid())
        self.assertEqual(list(serializer.errors), ["price"])

    def test_max_guests_range(self):
        for max_guests in (0, 21):
            with self.subTest(max_guests=max_guests):
                serializer = ListingCreateSerializer(data=self.create_payload(max_guests=max_guests))
                self.assertFalse(serializer.is_valid())
                self.assertEqual(list(serializer.errors), ["max_guests"])

    def test_partial_update(self):
        listing = create_listing()
        bad = ListingUpdateSerializer(listing, data={"price": 0}, partial=True)
        self.assertFalse(bad.is_valid())
        self.assertIn("price", bad.errors)
        good = ListingUpdateSerializer(listing, data={"title": "Neu"}, partial=True)
        self.assertTrue(good.is_valid(), good.errors)


class ListingSerializerTests(TestCase):
    def test_read_shape(self):
        listing = create_listing(max_guests=4, address=create_address(apartment="12"))
        data = ListingSerializer(listing).data
        self.assertEqual(data["max_guests"], 4)
        self.assertEqual(data["address"]["apartment"], "12")
        self.assertEqual(data["address"]["city"], "Berlin")
        self.assertEqual(data["address"]["land"], "Berlin")
        self.assertIsNone(data["address"]["district"])
        for name in ("rating", "views_count", "is_public"):
            self.assertNotIn(name, data)
