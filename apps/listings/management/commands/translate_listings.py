"""The translate_listings command: translates the public listings by Gemini."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.common.services.gemini import gemini_client
from apps.listings.services import ListingTranslationService


class Command(BaseCommand):
    """Run by hand or on a timer: the model answers in seconds, so API requests never wait for it."""

    help = "Translate the listings by Gemini: the languages without a text and the outdated machine translations"
    # client is not a command line option: a test passes its fake client with call_command(client=...).
    stealth_options = ("client",)

    def handle(self, *args: Any, **options: Any) -> None:
        """Translate the listings and print how many; without GEMINI_API_KEY send nothing."""
        client = options.get("client") or gemini_client()
        if client is None:
            self.stdout.write(self.style.WARNING(
                "GEMINI_API_KEY is empty in .env: no listing translated, visitors see the original text."))
            return
        translated, skipped, left = ListingTranslationService().translate_all(client)
        if left:
            # Not an error of the command (exit code 0): the next run goes on with the other listings.
            self.stdout.write(self.style.WARNING(
                f"Gemini daily limit is used up: translated {translated}, skipped {skipped}, left {left} for the next "
                "run."))
            return
        self.stdout.write(self.style.SUCCESS(f"Translated: {translated}, skipped: {skipped}."))
