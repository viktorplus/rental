"""Booking mails: the other side of a booking learns about a new request, an answer or a cancellation."""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.bookings.serializers import BookingSerializer
from apps.users.models import User

logger = logging.getLogger(__name__)

SUBJECTS = {
    BookingStatus.PENDING: _("New booking request: %(listing_title)s"),
    BookingStatus.CONFIRMED: _("Booking confirmed: %(listing_title)s"),
    BookingStatus.REJECTED: _("Booking rejected: %(listing_title)s"),
    BookingStatus.CANCELLED: _("Booking cancelled: %(listing_title)s"),
}
# The body shows the booking as the API shows it to both sides: BookingSerializer decides what is visible,
# so the tenant's name appears only where tenant_name has it, and no id of a person gets into a mail.
BODY = _("Listing: %(listing_title)s\nDates: %(start_date)s - %(end_date)s\nGuests: %(guests)s\n"
         "Tenant: %(tenant_name)s\nStatus: %(status)s\nCancellation reason: %(cancellation_reason)s\n")


def notify_booking_party(booking: Booking, actor: User) -> None:
    """Mail the side of the booking that did not act.

    The landlord learns about a request or a tenant's cancellation, the tenant about the landlord's answer or
    cancellation. Any failure of the mail is written to the log: the booking is already saved, its answer stays.
    """
    try:
        # The mail goes to another person than the one whose request is answered now: it is in the language of the
        # site, not of that request. Not a decorator: it would share one saved language between all threads.
        with translation.override(settings.LANGUAGE_CODE):
            landlord_acted = actor.pk != booking.tenant_id
            recipient = booking.tenant if landlord_acted else booking.listing.owner
            data = BookingSerializer(booking).data
            # A hidden name and an empty reason are printed as "-".
            values = {**data, "tenant_name": data["tenant_name"] or "-",
                      "cancellation_reason": data["cancellation_reason"] or "-"}
            # A subject is one line: a line break in the title of the listing becomes a space.
            subject = " ".join((SUBJECTS[booking.status] % values).split())
            send_mail(subject, BODY % values, None, [recipient.email])
    except Exception:
        # Any failure ends here: a refused connection, a timeout, an SMTP error answer (all OSError). The booking is
        # committed already: an exception raised here would turn its answer into a 500.
        logger.exception("Booking %s: the %s mail was not sent", booking.pk, booking.status)
