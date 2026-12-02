"""The geocode_addresses command: looks up the coordinates of the addresses that have none."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.listings.services import GeocodingService


class Command(BaseCommand):
    """Run by hand or once a day: addresses the geocoder missed after saving (no network, not found) get another try."""

    help = "Look up the coordinates of addresses without them in Nominatim (OpenStreetMap), one request a second"

    def add_arguments(self, parser: CommandParser) -> None:
        """--limit: look up not more than this many addresses in one run."""
        parser.add_argument("--limit", type=int, default=None,
                            help="Look up not more than this many addresses; the rest wait for the next run")

    def handle(self, *args: Any, **options: Any) -> None:
        """Look the addresses up and print how many got coordinates; without NOMINATIM_USER_AGENT send nothing."""
        if options["limit"] is not None and options["limit"] < 1:
            raise CommandError("--limit must be 1 or more: it is the number of addresses to look up in this run.")
        service = GeocodingService()
        if service.geocoder is None:
            self.stdout.write(self.style.WARNING(
                "NOMINATIM_USER_AGENT is empty in .env: no address looked up, nothing sent."))
            return
        geocoded, failed = service.geocode_missing(options["limit"])
        self.stdout.write(self.style.SUCCESS(f"Geocoded: {geocoded}. Not found: {failed}."))
