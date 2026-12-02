"""The complete_bookings command: completes finished stays and expires requests nobody answered in time."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.bookings.services import BookingService


class Command(BaseCommand):
    """Run once an hour (cron, a scheduled task): the service moves each booking along the transition table."""

    help = "Complete confirmed bookings whose check-out day has come, expire requests whose check-in day has passed"

    def handle(self, *args: Any, **options: Any) -> None:
        """Ask the service to move the bookings and print how many moved."""
        completed, expired = BookingService().complete_bookings()
        self.stdout.write(self.style.SUCCESS(f"Completed: {completed}. Expired: {expired}."))
