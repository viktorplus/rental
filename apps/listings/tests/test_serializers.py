"""Tests of the listings serializers: places, address and listing, without HTTP."""

from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, TestCase

from apps.common.tests.factories import create_address, create_listing, create_user
from apps.listings.constants import DESCRIPTION_MAX_LENGTH
from apps.listings.models import City, District, Land
from apps.listings.serializers import (
    AddressSerializer,
    AddressWriteSerializer,
    CitySerializer,
    DistrictSerializer,
    LandSerializer,
    ListingCreateSerializer,
    ListingSerializer,
    ListingUpdateSerializer,
)


class LocationSerializerTests(TestCase):
    """Place dictionaries in an API response."""

    def test_city_has_land_name_and_nested_districts(self) -> None:
        """A city comes with the name of its land and the list of its districts."""
        land = Land.objects.create(name="Bayern")
        city = City.objects.create(land=land, name="München")
        District.objects.create(city=city, name="Schwabing")
        data = CitySerializer(city).data
        self.assertEqual(data["land_name"], "Bayern")
        self.assertEqual([district["name"] for district in data["districts"]], ["Schwabing"])

    def test_all_fields_read_only(self) -> None:
        """Place dictionaries are read only: their serializers have no writable field."""
        for serializer_class in (LandSerializer, DistrictSerializer, CitySerializer):
            with self.subTest(serializer=serializer_class.__name__):
                fields = serializer_class().fields
                self.assertEqual([name for name, field in fields.items() if not field.read_only], [])


class AddressWriteSerializerTests(TestCase):
    """An address in the input: the district rule, an optional apartment, an existing address."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create an address that is already in the database and take its city."""
        cls.address = create_address(street="Torstraße", house_number="7")
        cls.city = cls.address.city

    def payload(self, **fields: Any) -> dict[str, Any]:
        """Collect the address input in the same city."""
        return {"city": self.city.id, "street": "Torstraße", "house_number": "8", "postal_code": "10119", **fields}

    def test_district_of_another_city_is_rejected(self) -> None:
        """A district of another city: an error on the district field."""
        other_city = City.objects.create(land=self.city.land, name="Potsdam")
        district = District.objects.create(city=other_city, name="Babelsberg")
        serializer = AddressWriteSerializer(data=self.payload(district=district.id))
        self.assertFalse(serializer.is_valid())
        self.assertIn("district", serializer.errors)

    def test_existing_address_is_valid(self) -> None:
        """An address already in the database passes: no uniqueness check here, the service finds the address."""
        data = self.payload(house_number="7")
        self.assertTrue(AddressWriteSerializer(data=data).is_valid())

    def test_apartment_is_optional(self) -> None:
        """The apartment may be sent or left out."""
        serializer = AddressWriteSerializer(data=self.payload(apartment="12"))
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["apartment"], "12")


class ListingWriteSerializerTests(TestCase):
    """A listing in the input: creation with an address and a partial edit."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create an address to take its city."""
        cls.address = create_address()

    def payload(self, **fields: Any) -> dict[str, Any]:
        """Collect the listing fields without the address."""
        return {"title": "Altbau", "description": "Hell", "price": "80.00", "rooms": 2, "max_guests": 4,
                "housing_type": "apartment", **fields}

    def create_payload(self, **fields: Any) -> dict[str, Any]:
        """Collect the input of a new listing together with the address."""
        address = {"city": self.address.city_id, "street": "Torstraße", "house_number": "99", "postal_code": "10119"}
        return self.payload(address=address, **fields)

    def test_create_with_address_is_valid(self) -> None:
        """A listing with a nested address passes."""
        serializer = ListingCreateSerializer(data=self.create_payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_price_zero_is_rejected(self) -> None:
        """A zero price: an error on the price field."""
        serializer = ListingCreateSerializer(data=self.create_payload(price="0"))
        self.assertFalse(serializer.is_valid())
        self.assertEqual(list(serializer.errors), ["price"])

    def test_description_longer_than_limit_is_rejected(self) -> None:
        """A description longer than the model limit: an error on the description field."""
        serializer = ListingCreateSerializer(data=self.create_payload(description="x" * (DESCRIPTION_MAX_LENGTH + 1)))
        self.assertFalse(serializer.is_valid())
        self.assertEqual(list(serializer.errors), ["description"])

    def test_max_guests_range(self) -> None:
        """Fewer than MIN_GUESTS or more than MAX_GUESTS guests: an error on the max_guests field."""
        for max_guests in (0, 21):
            with self.subTest(max_guests=max_guests):
                serializer = ListingCreateSerializer(data=self.create_payload(max_guests=max_guests))
                self.assertFalse(serializer.is_valid())
                self.assertEqual(list(serializer.errors), ["max_guests"])

    def test_partial_update(self) -> None:
        """A partial edit checks only the fields that were sent."""
        listing = create_listing()
        bad = ListingUpdateSerializer(listing, data={"price": 0}, partial=True)
        self.assertFalse(bad.is_valid())
        self.assertIn("price", bad.errors)
        good = ListingUpdateSerializer(listing, data={"title": "Neu"}, partial=True)
        self.assertTrue(good.is_valid(), good.errors)


class ListingSerializerTests(TestCase):
    """A listing in an API response."""

    def test_read_shape(self) -> None:
        """The response has guests, the address with the apartment, city and land names and the counts; no rating."""
        listing = create_listing(max_guests=4, address=create_address(apartment="12"))
        data = ListingSerializer(listing).data
        self.assertEqual(data["max_guests"], 4)
        self.assertEqual(data["address"]["apartment"], "12")
        self.assertEqual(data["address"]["city"], "Berlin")
        self.assertEqual(data["address"]["land"], "Berlin")
        self.assertIsNone(data["address"]["district"])
        self.assertEqual((data["reviews_count"], data["views_count"]), (0, 0))
        for name in ("rating", "is_public", "owner"):
            self.assertNotIn(name, data)

    def test_is_mine_only_for_owner(self) -> None:
        """is_mine is true for the owner; another user, a guest and a response without a request get false."""
        listing = create_listing()
        request = RequestFactory().get("/")
        for user, expected in ((listing.owner, True), (create_user("other@example.com"), False),
                               (AnonymousUser(), False)):
            with self.subTest(user=str(user)):
                request.user = user
                self.assertIs(ListingSerializer(listing, context={"request": request}).data["is_mine"], expected)
        self.assertIs(ListingSerializer(listing).data["is_mine"], False)

    def test_all_fields_read_only(self) -> None:
        """A listing and its nested address in a response have no writable field."""
        for serializer_class in (ListingSerializer, AddressSerializer):
            with self.subTest(serializer=serializer_class.__name__):
                fields = serializer_class().fields
                self.assertEqual([name for name, field in fields.items() if not field.read_only], [])
