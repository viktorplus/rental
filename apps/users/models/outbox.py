"""The mail queue: a mail is a row first, written in the transaction of the change it tells about."""

from django.db import models

from apps.common.models import UUIDModel


class OutboxMail(UUIDModel):
    """A mail to send or already sent.

    The row is committed together with the change (a registration, a booking): a rolled back change leaves no mail,
    and a mail that the process did not manage to send stays here for the send_mails command. A reset request is a row
    for any email, without a subject and a body: the sender writes them only when an active user has the email, and
    deletes the row otherwise.
    """

    to = models.EmailField()
    subject = models.TextField()
    # Emptied once the mail is sent: a body may carry a link that opens the account.
    body = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)
    is_reset_request = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at", "pk"]
        # The senders look for the mails without sent_at, the oldest first.
        indexes = [models.Index(fields=["sent_at", "created_at"], name="users_outbox_waiting_idx")]

    def __str__(self) -> str:
        """The address and the subject."""
        return f"{self.to}: {self.subject}"
