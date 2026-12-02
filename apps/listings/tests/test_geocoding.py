"""Tests of the address coordinates: the geocoder after a new or changed address, the command, the API and the admin.

No test reaches Nominatim: urlopen of the geocoding module is replaced by a fake answer or a fake failure.
"""

import io
import json
import socket
from decimal import Decimal
from typing import Any
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.forms.models import model_to_dict
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.common.tests.factories import bearer, create_address, create_landlord, create_listing
from apps.listings.constants import (
    GEOCODE_INTERVAL_SECONDS,
    GEOCODE_MAX_ANSWER_BYTES,
    MAX_LATITUDE,
    NOMINATIM_COUNTRY_CODE,
)
from apps.listings.models import Address, City, Land

URLOPEN = "apps.listings.services.geocoding.urlopen"
SLEEP = "apps.listings.services.geocoding.time.sleep"
USER_AGENT = "rental-tests/1.0"
# Coordinates as Nominatim writes them: strings with seven decimal places, one more than the field keeps.
FOUND = [{"lat": "52.5291234", "lon": "13.4013456", "display_name": "5, Torstraße, Mitte, Berlin, 10119"}]
FOUND_COORDINATES = (Decimal("52.529123"), Decimal("13.401346"))
# An answer the address refuses: full_clean() raises ValidationError on a latitude beyond the pole.
OUT_OF_RANGE = [{"lat": str(MAX_LATITUDE + 1), "lon": "13.4013456"}]


def answer(data: Any) -> mock.MagicMock:
    """Return a fake HTTP answer with this JSON body, usable as the context manager urlopen returns."""
    response = mock.MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps(data).encode()
    return response


def long_answer(data: Any, size: int) -> mock.MagicMock:
    """Return a fake HTTP answer: this JSON body padded with spaces to size bytes; read(n) gives the first n bytes."""
    body = json.dumps(data).encode().ljust(size, b" ")
    response = mock.MagicMock()
    response.__enter__.return_value.read.side_effect = lambda limit=-1: body if limit < 0 else body[:limit]
    return response


def coordinates(address: Address) -> tuple[Decimal | None, Decimal | None]:
    """Return the stored latitude and longitude of the address."""
    address.refresh_from_db()
    return address.latitude, address.longitude


@override_settings(NOMINATIM_USER_AGENT=USER_AGENT)
class ListingCreateGeocodingTests(TestCase):
    """POST listings/ with a new address looks its coordinates up once the transaction commits."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a verified landlord and the city Berlin."""
        cls.landlord = create_landlord()
        cls.city = City.objects.create(name="Berlin", land=Land.objects.create(name="Berlin"))

    def post(self, **address: Any) -> Any:
        """Send POST listings/ as the landlord and run the after-commit callbacks; address keys replace defaults."""
        data = {
            "title": "Altbau in Mitte", "description": "Hell", "price": "80.00", "rooms": 2, "max_guests": 3,
            "housing_type": "apartment",
            "address": {"city": str(self.city.pk), "street": "Torstraße", "house_number": "5", "apartment": "",
                        "postal_code": "10119", **address},
        }
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post("/api/v1/listings/", data, format="json", **bearer(self.landlord))

    def created_address(self) -> Address:
        """Return the one address the request has created."""
        return Address.objects.get(street="Torstraße", house_number="5")

    def test_found_address_gets_coordinates(self) -> None:
        """Nominatim finds the address: the coordinates are stored, rounded to the precision of the field."""
        with mock.patch(URLOPEN, return_value=answer(FOUND)) as urlopen:
            response = self.post()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(coordinates(self.created_address()), FOUND_COORDINATES)
        request = urlopen.call_args.args[0]
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(request.get_header("User-agent"), USER_AGENT)
        self.assertEqual((query["street"], query["postalcode"], query["city"], query["countrycodes"]),
                         (["5 Torstraße"], ["10119"], ["Berlin"], [NOMINATIM_COUNTRY_CODE]))

    def test_failure_leaves_the_address_without_coordinates(self) -> None:
        """Not found, a failure of the network or the answer, coordinates out of range: 201, none stored, a warning."""
        failures = {
            "not found": {"return_value": answer([])},
            "out of range": {"return_value": answer(OUT_OF_RANGE)},
            "timeout": {"side_effect": TimeoutError("timed out")},
            "network": {"side_effect": URLError(socket.gaierror("getaddrinfo failed"))},
            "error answer": {"side_effect": HTTPError("url", 503, "Service Unavailable", {}, None)},
            "not json": {"return_value": answer("<html>")},
            "too long": {"return_value": long_answer(FOUND, GEOCODE_MAX_ANSWER_BYTES + 1)},
        }
        for number, (name, failure) in enumerate(failures.items()):
            with self.subTest(name), mock.patch(URLOPEN, **failure), self.assertLogs("apps", "WARNING"):
                response = self.post(house_number=str(number + 10))
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.data["address"]["latitude"], None)
            address = Address.objects.get(house_number=str(number + 10))
            self.assertEqual(coordinates(address), (None, None))

    def test_client_coordinates_are_ignored(self) -> None:
        """Coordinates sent by the client are not input: the address keeps the coordinates of the geocoder."""
        with mock.patch(URLOPEN, return_value=answer([])):
            response = self.post(latitude="1.000000", longitude="2.000000")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(coordinates(self.created_address()), (None, None))

    def test_known_address_is_not_looked_up_again(self) -> None:
        """A listing on an address that is already stored makes no request: the address keeps its coordinates."""
        create_address(house_number="5")
        with mock.patch(URLOPEN) as urlopen:
            self.assertEqual(self.post().status_code, 201)
        urlopen.assert_not_called()

    @override_settings(NOMINATIM_USER_AGENT="")
    def test_empty_user_agent_sends_no_request(self) -> None:
        """Without NOMINATIM_USER_AGENT the address is saved without coordinates and nothing is sent."""
        with mock.patch(URLOPEN) as urlopen:
            self.assertEqual(self.post().status_code, 201)
        urlopen.assert_not_called()
        self.assertEqual(coordinates(self.created_address()), (None, None))


class AddressCoordinatesConstraintTests(TestCase):
    """The database keeps both coordinates or none, each within its range, even past the model checks."""

    def test_one_coordinate_or_out_of_range_is_refused(self) -> None:
        """A latitude without a longitude and a latitude beyond the pole break address_coordinates_valid."""
        address = create_address()
        for values in ({"latitude": Decimal("52")}, {"latitude": Decimal("91"), "longitude": Decimal("13")}):
            with (self.subTest(values), self.assertRaisesMessage(IntegrityError, "address_coordinates_valid"),
                  transaction.atomic()):
                Address.objects.filter(pk=address.pk).update(**values)


class ListingCoordinatesOutputTests(TestCase):
    """The address of a listing in a response carries the stored coordinates."""

    client_class = APIClient

    def test_card_and_catalog_show_coordinates(self) -> None:
        """The card and the catalog show latitude and longitude of the address as decimal strings."""
        address = create_address()
        Address.objects.filter(pk=address.pk).update(latitude=FOUND_COORDINATES[0], longitude=FOUND_COORDINATES[1])
        listing = create_listing(owner=create_landlord(), address=address)
        card = self.client.get(f"/api/v1/listings/{listing.pk}/").data["address"]
        listed = self.client.get("/api/v1/listings/").data["results"][0]["address"]
        for shown in (card, listed):
            self.assertEqual((shown["latitude"], shown["longitude"]), ("52.529123", "13.401346"))


@override_settings(NOMINATIM_USER_AGENT=USER_AGENT)
class AddressAdminGeocodingTests(TestCase):
    """A changed street, house, postal code or city in the admin looks the coordinates up again."""

    def setUp(self) -> None:
        """Log in as the superuser; create an address with old coordinates."""
        self.client.force_login(get_user_model().objects.create_superuser(
            email="admin@example.com", first_name="Admin", last_name="User"))
        self.address = create_address(house_number="5")
        Address.objects.filter(pk=self.address.pk).update(latitude=Decimal("1"), longitude=Decimal("2"))
        self.address.refresh_from_db()

    def save(self, **fields: Any) -> Any:
        """Send the change form of the address with these fields changed, running the after-commit callbacks."""
        data = {key: value for key, value in model_to_dict(self.address).items() if value is not None}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("admin:listings_address_change", args=[self.address.pk]),
                                    {**data, **fields})

    def test_new_street_gets_new_coordinates(self) -> None:
        """A new street: the coordinates of the new place replace the old ones."""
        with mock.patch(URLOPEN, return_value=answer(FOUND)):
            self.assertEqual(self.save(street="Invalidenstraße").status_code, 302)
        self.assertEqual(coordinates(self.address), FOUND_COORDINATES)

    def test_new_street_not_found_drops_old_coordinates(self) -> None:
        """A new street that is not found: the old coordinates are gone, they belonged to another place."""
        with mock.patch(URLOPEN, return_value=answer([])), self.assertLogs("apps", "WARNING"):
            self.assertEqual(self.save(street="Invalidenstraße").status_code, 302)
        self.assertEqual(coordinates(self.address), (None, None))

    def test_new_apartment_keeps_coordinates(self) -> None:
        """The apartment is not a part of the place: the coordinates stay and nothing is sent."""
        with mock.patch(URLOPEN) as urlopen:
            self.assertEqual(self.save(apartment="3").status_code, 302)
        urlopen.assert_not_called()
        self.assertEqual(coordinates(self.address), (Decimal("1"), Decimal("2")))

    def test_coordinates_are_not_in_the_form(self) -> None:
        """Coordinates sent with the form change nothing: the admin shows them read-only."""
        with mock.patch(URLOPEN) as urlopen:
            self.assertEqual(self.save(latitude="10", longitude="20").status_code, 302)
        urlopen.assert_not_called()
        self.assertEqual(coordinates(self.address), (Decimal("1"), Decimal("2")))


@override_settings(NOMINATIM_USER_AGENT=USER_AGENT)
class GeocodeAddressesCommandTests(TestCase):
    """geocode_addresses looks up the addresses without coordinates, one request a second."""

    def run_command(self, *args: str) -> str:
        """Run the command and return what it printed."""
        out = io.StringIO()
        call_command("geocode_addresses", *args, stdout=out)
        return out.getvalue()

    def test_command_pauses_between_requests(self) -> None:
        """Four addresses without coordinates and one with them: four requests with a pause between each two.

        An answer out of range counts as not found and the next address is still looked up.
        """
        found, missing, refused, also_found = (create_address(house_number=number) for number in ("1", "2", "3", "4"))
        located = create_address(house_number="5")
        Address.objects.filter(pk=located.pk).update(latitude=Decimal("1"), longitude=Decimal("2"))
        answers = {"1 Torstraße": FOUND, "2 Torstraße": [], "3 Torstraße": OUT_OF_RANGE, "4 Torstraße": FOUND}

        def urlopen(request: Any, timeout: float) -> mock.MagicMock:
            """Answer by the street of the request."""
            return answer(answers[parse_qs(urlsplit(request.full_url).query)["street"][0]])

        with (mock.patch(URLOPEN, side_effect=urlopen) as fake, mock.patch(SLEEP) as sleep,
              self.assertLogs("apps", "WARNING")):
            output = self.run_command()
        self.assertEqual(output.strip(), "Geocoded: 2. Not found: 2.")
        self.assertEqual(fake.call_count, 4)
        self.assertEqual(sleep.call_args_list, [mock.call(GEOCODE_INTERVAL_SECONDS)] * 3)
        self.assertEqual([coordinates(address) for address in (found, missing, refused, also_found)],
                         [FOUND_COORDINATES, (None, None), (None, None), FOUND_COORDINATES])
        self.assertEqual(coordinates(located), (Decimal("1"), Decimal("2")))

    def test_limit_stops_after_that_many_addresses(self) -> None:
        """--limit 1 sends one request and leaves the other addresses for the next run."""
        create_address(house_number="1")
        create_address(house_number="2")
        with mock.patch(URLOPEN, return_value=answer(FOUND)) as fake, mock.patch(SLEEP):
            output = self.run_command("--limit", "1")
        self.assertEqual(output.strip(), "Geocoded: 1. Not found: 0.")
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(Address.objects.filter(latitude__isnull=True).count(), 1)

    def test_limit_below_one_is_refused(self) -> None:
        """--limit 0 or a negative number is a command error with a text, and nothing is sent."""
        create_address()
        for limit in ("0", "-1"):
            with self.subTest(limit=limit), mock.patch(URLOPEN) as urlopen:
                with self.assertRaisesMessage(CommandError, "--limit must be 1 or more"):
                    self.run_command("--limit", limit)
                urlopen.assert_not_called()

    @override_settings(NOMINATIM_USER_AGENT="")
    def test_empty_user_agent_sends_no_request(self) -> None:
        """Without NOMINATIM_USER_AGENT the command says so and sends nothing."""
        create_address()
        with mock.patch(URLOPEN) as urlopen:
            output = self.run_command()
        urlopen.assert_not_called()
        self.assertIn("NOMINATIM_USER_AGENT is empty", output)
