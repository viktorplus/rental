"""The send_mails command: sends the queued mails that the mail thread did not manage to send."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.users.constants import SEND_MAILS_LIMIT
from apps.users.services.mails import send_pending


class Command(BaseCommand):
    """Run by a timer: mails left behind by a stopped process or a mail server that was down go out now."""

    help = "Send the mails that wait in the queue, the oldest first; a refused mail stays for the next run"

    def add_arguments(self, parser: CommandParser) -> None:
        """--limit: try not more than this many mails in one run."""
        parser.add_argument("--limit", type=int, default=SEND_MAILS_LIMIT,
                            help="Try not more than this many mails; the rest wait for the next run")

    def handle(self, *args: Any, **options: Any) -> None:
        """Send the waiting mails and print how many went and how many were refused."""
        if options["limit"] < 1:
            raise CommandError("--limit must be 1 or more: it is the number of mails to try in this run.")
        sent, failed = send_pending(options["limit"])
        self.stdout.write(self.style.SUCCESS(f"Sent: {sent}. Failed: {failed}."))
