"""Coordinates of addresses from Nominatim (OpenStreetMap): latitude and longitude by street, house, postal code, city.

The network is only in NominatimGeocoder; the service decides when to ask and stores the answer. Not found and any
failure of the network leave the address without coordinates and go to the log: an address is never refused because
of the geocoder.
"""

import json
import logging
import time
from decimal import ROUND_HALF_UP, Decimal
from functools import partial
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.listings.constants import (
    COORDINATE_DECIMAL_PLACES,
    GEOCODE_INTERVAL_SECONDS,
    GEOCODE_MAX_ANSWER_BYTES,
    GEOCODE_TIMEOUT_SECONDS,
    NOMINATIM_COUNTRY_CODE,
    NOMINATIM_SEARCH_URL,
)
from apps.listings.models import Address
from apps.listings.repositories import ListingRepository

logger = logging.getLogger(__name__)

# One unit of the last stored decimal place: Nominatim answers with more places than the field keeps.
COORDINATE_STEP = Decimal(1).scaleb(-COORDINATE_DECIMAL_PLACES)

type Coordinates = tuple[Decimal, Decimal]


class GeocodingError(Exception):
    """Nominatim did not answer, or answered with something that is not a list of search results."""


class NominatimGeocoder:
    """One search request to Nominatim for one address; the usage policy asks for an own User-Agent."""

    def __init__(self, user_agent: str) -> None:
        self.user_agent = user_agent

    def locate(self, address: Address) -> Coordinates | None:
        """Return the coordinates of the address, None when it is not found; raise GeocodingError on a failure."""
        query = urlencode({
            "street": f"{address.house_number} {address.street}", "postalcode": address.postal_code,
            "city": address.city.name, "countrycodes": NOMINATIM_COUNTRY_CODE, "format": "jsonv2", "limit": 1,
        })
        request = Request(f"{NOMINATIM_SEARCH_URL}?{query}", headers={"User-Agent": self.user_agent})
        try:
            with urlopen(request, timeout=GEOCODE_TIMEOUT_SECONDS) as response:
                # One byte over the limit tells a long body from one that fits exactly.
                body = response.read(GEOCODE_MAX_ANSWER_BYTES + 1)
            if len(body) > GEOCODE_MAX_ANSWER_BYTES:
                raise ValueError("the answer is longer than GEOCODE_MAX_ANSWER_BYTES")
            results = json.loads(body)
            if not results:
                return None
            # Decimal from the string: a float would bring its binary error into the stored value.
            latitude, longitude = (Decimal(results[0][key]).quantize(COORDINATE_STEP, rounding=ROUND_HALF_UP)
                                   for key in ("lat", "lon"))
        # OSError: a refused connection, a timeout, an error answer (URLError and HTTPError are OSErrors);
        # HTTPException: a broken answer; the rest: a body that is not a list of results with lat and lon.
        except (OSError, HTTPException, ValueError, LookupError, TypeError, ArithmeticError) as exc:
            raise GeocodingError(f"{type(exc).__name__}: {exc}") from exc
        return latitude, longitude


class GeocodingService:
    """Looks up and stores the coordinates of addresses; without NOMINATIM_USER_AGENT it sends nothing."""

    def __init__(self, repository: ListingRepository | None = None) -> None:
        # The repository is passed in from outside: a test can substitute its own.
        self.repository = repository or ListingRepository()
        user_agent = settings.NOMINATIM_USER_AGENT
        self.geocoder = NominatimGeocoder(user_agent) if user_agent else None

    def geocode(self, address: Address) -> bool:
        """Look the address up and store what is found; return whether coordinates were stored.

        Not found, a failure and coordinates the address refuses (full_clean) leave the address as it was and write a
        warning to the log.
        """
        if self.geocoder is None:
            return False
        try:
            found = self.geocoder.locate(address)
        except GeocodingError as exc:
            logger.warning("Address %s: no coordinates, the geocoder failed: %s", address.pk, exc)
            return False
        if found is None:
            logger.warning("Address %s: no coordinates, the geocoder did not find it", address.pk)
            return False
        before = address.latitude, address.longitude
        address.latitude, address.longitude = found
        try:
            address.full_clean()
        except ValidationError as exc:
            address.latitude, address.longitude = before
            logger.warning("Address %s: no coordinates, the found ones are refused: %s", address.pk, exc.messages)
            return False
        self.repository.update_address(address, ["latitude", "longitude", "updated_at"])
        logger.info("Address %s: coordinates %s, %s", address.pk, *found)
        return True

    def geocode_missing(self, limit: int | None = None) -> tuple[int, int]:
        """Look up the addresses without coordinates, one request a second; return (geocoded, not geocoded)."""
        geocoded = failed = 0
        for index, address in enumerate(self.repository.addresses_without_coordinates()[:limit]):
            if index:
                # The usage policy of Nominatim: one request a second at most.
                time.sleep(GEOCODE_INTERVAL_SECONDS)
            if self.geocode(address):
                geocoded += 1
            else:
                failed += 1
        return geocoded, failed


def geocode_after_commit(address: Address) -> None:
    """Look the coordinates of the saved address up once the transaction commits; a rollback sends nothing.

    The request to Nominatim does not hold the transaction open, but it runs in the same HTTP request: the answer waits
    for it up to GEOCODE_TIMEOUT_SECONDS per connection and read, the DNS lookup before it is not bounded by that.
    Lookups after a save are not spaced out: only geocode_missing keeps one request a second. robust: an unexpected
    error of the callback goes to the log instead of turning the answer of a committed request into a 500.
    """
    service = GeocodingService()
    if service.geocoder is not None:
        transaction.on_commit(partial(service.geocode, address), robust=True)
