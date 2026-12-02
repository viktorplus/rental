"""Database queries for bookings."""

from collections.abc import Iterable
from datetime import date
from uuid import UUID

from django.db.models import Q, QuerySet

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.listings.models import Listing
from apps.users.models import User

# Statuses that do not hold the dates: such a booking will not take place.
FREE_STATUSES = (BookingStatus.REJECTED, BookingStatus.CANCELLED, BookingStatus.EXPIRED)


def stale_pending(today: date) -> Q:
    """A request whose check-in day has passed without an answer: it holds neither the dates nor the limit."""
    # The check-in day itself has not passed yet: on that day the landlord can still answer.
    return Q(status=BookingStatus.PENDING, start_date__lt=today)


class BookingRepository:
    """Queries for bookings: it knows the ORM, but neither HTTP nor the rules of the project."""

    def has_overlap(self, listing: Listing, start: date, end: date, today: date) -> bool:
        """Answer whether a booking that holds the listing overlaps the stay from start to end."""
        # Two stays overlap when each begins before the other ends. A check-out on the day of another check-in is
        # no overlap: the night before the check-out is the last one. exists() asks the database for one row only.
        return (
            Booking.objects.filter(listing=listing, start_date__lt=end, end_date__gt=start)
            .exclude(status__in=FREE_STATUSES)
            .exclude(stale_pending(today))
            .exists()
        )

    def lock_tenant(self, tenant_id: UUID) -> None:
        """Lock the tenant row until the transaction ends: the requests of one tenant are counted one at a time."""
        # SELECT ... FOR UPDATE on the users row: a second booking of the same tenant waits here.
        # Works only inside transaction.atomic(); SQLite has no row locks and ignores it.
        User.objects.select_for_update().filter(pk=tenant_id).first()

    def count_pending(self, tenant: User, today: date) -> int:
        """Count the requests of the tenant that still wait for an answer."""
        return Booking.objects.filter(tenant=tenant, status=BookingStatus.PENDING).exclude(stale_pending(today)).count()

    def for_tenant(self, user: User, statuses: Iterable[str] | None = None) -> QuerySet[Booking]:
        """Return the bookings of the tenant, only with these statuses if given; the latest check-in first."""
        return self._with_statuses(self._with_listing().filter(tenant=user), statuses)

    def incoming(self, user: User, statuses: Iterable[str] | None = None) -> QuerySet[Booking]:
        """Return the bookings of the landlord's listings, of deleted listings too; the latest check-in first."""
        return self._with_statuses(self._with_listing().filter(listing__owner=user), statuses)

    def get(self, booking_id: UUID) -> Booking | None:
        """Return the booking with this pk, or None: what to do then is the service's choice."""
        return self._with_listing().filter(pk=booking_id).first()

    def create(self, booking: Booking) -> Booking:
        """Save a new booking."""
        booking.save()
        return booking

    @staticmethod
    def _with_listing() -> QuerySet[Booking]:
        """Return the bookings together with their listing."""
        # BookingSerializer reads listing.title (listing_title) and the tenant's name (tenant_name), IsBookingParty
        # reads listing.owner_id: the listing and the tenant come in the same query (JOIN), not in a query per booking.
        # Booking.objects, not Listing.objects: a booking of a softly deleted listing keeps its listing.
        # pk last: bookings with the same check-in and creation time keep one order, the pages do not overlap.
        return Booking.objects.select_related("listing", "tenant").order_by("-start_date", "-created_at", "pk")

    @staticmethod
    def _with_statuses(bookings: QuerySet[Booking], statuses: Iterable[str] | None) -> QuerySet[Booking]:
        """Leave only these statuses; None leaves all bookings."""
        return bookings if statuses is None else bookings.filter(status__in=statuses)
