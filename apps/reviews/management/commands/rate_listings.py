"""The rate_listings command: rates every pair "full address + owner" with reviews by Gemini."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.common.services.gemini import gemini_client
from apps.reviews.services.ai_rating import AiRatingService


class Command(BaseCommand):
    """Run by hand or once a day: the model answers in seconds, so API requests never wait for it."""

    help = "Rate every address + owner pair with reviews by Gemini and store the score and the summaries"
    # client is not a command line option: a test passes its fake client with call_command(client=...).
    stealth_options = ("client",)

    def handle(self, *args: Any, **options: Any) -> None:
        """Delete the ratings of pairs without live reviews, then rate the pairs; without GEMINI_API_KEY rate none."""
        service = AiRatingService()
        deleted = service.delete_unreviewed()
        client = options.get("client") or gemini_client()
        if client is None:
            self.stdout.write(self.style.WARNING(
                f"GEMINI_API_KEY is empty in .env: no pair rated; deleted the ratings of {deleted} pairs "
                "without reviews, the other ratings stay as they are."))
            return
        rated, skipped, left = service.rate_all(client)
        if left:
            # Not an error of the command (exit code 0): the next run goes on, unrated pairs first.
            self.stdout.write(self.style.WARNING(
                f"Gemini daily limit is used up: rated {rated}, skipped {skipped}, left {left} for the next run."))
            return
        self.stdout.write(self.style.SUCCESS(f"Rated: {rated}, skipped: {skipped}."))
