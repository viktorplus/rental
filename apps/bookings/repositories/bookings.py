"""Database queries for bookings."""

from collections.abc import Iterable
from datetime import date
from uuid import UUID

from django.db.models import Case, F, Prefetch, Q, QuerySet, When

from apps.bookings.choices import STATE_STATUSES, BookingState, BookingStatus
from apps.bookings.constants import FREE_STATUSES
from apps.bookings.models import Booking, stay_over
from apps.listings.models import Listing
from apps.reviews.models import Review
from apps.users.models import User

# The latest check-in first; pk last: bookings with the same check-in and creation time keep one order, the pages do
# not overlap.
LATEST_FIRST = ("-start_date", "-created_at", "pk")


def stale_pending(today: date) -> Q:
    """A request whose check-in day has passed without an answer: it holds neither the dates nor the limit."""
    # The check-in day itself has not passed yet: on that day the landlord can still answer.
    return Q(status=BookingStatus.PENDING, start_date__lt=today)


def occupying(start: date, end: date, today: date) -> QuerySet[Booking]:
    """Return the bookings that hold a night of the stay from start to end: the overlap rule of a new booking."""
    # Two stays overlap when each begins before the other ends. A check-out on the day of another check-in is
    # no overlap: the night before the check-out is the last one.
    return (
        Booking.objects.filter(start_date__lt=end, end_date__gt=start)
        .exclude(status__in=FREE_STATUSES)
        .exclude(stale_pending(today))
    )


class BookingRepository:
    """Queries for bookings: it knows the ORM, but neither HTTP nor the rules of the project."""

    def has_overlap(self, listing: Listing, start: date, end: date, today: date) -> bool:
        """Answer whether a booking that holds the listing overlaps the stay from start to end."""
        # exists() asks the database for one row only.
        return occupying(start, end, today).filter(listing=listing).exists()

    def lock_tenant(self, tenant_id: UUID) -> None:
        """Lock the tenant row until the transaction ends: the requests of one tenant are counted one at a time."""
        # SELECT ... FOR UPDATE on the users row: a second booking of the same tenant waits here.
        # Works only inside transaction.atomic(); SQLite has no row locks and ignores it.
        User.objects.select_for_update().filter(pk=tenant_id).first()

    def count_pending(self, tenant: User, today: date) -> int:
        """Count the requests of the tenant that still wait for an answer."""
        return Booking.objects.filter(tenant=tenant, status=BookingStatus.PENDING).exclude(stale_pending(today)).count()

    def lock_waiting(self, listing: Listing, today: date) -> list[Booking]:
        """Return the requests of the listing that still wait for an answer, their rows locked until the end."""
        # SELECT ... FOR UPDATE: a confirmation of one of them at the same moment waits here, then sees the new status.
        return list(Booking.objects.select_for_update().filter(listing=listing, status=BookingStatus.PENDING)
                    .exclude(stale_pending(today)))

    def for_tenant(self, user: User, statuses: Iterable[str] | None = None) -> QuerySet[Booking]:
        """Return the bookings of the tenant, only with these statuses if given; the latest check-in first."""
        return self._with_statuses(self._with_listing().filter(tenant=user), statuses)

    def incoming(self, user: User, today: date, statuses: Iterable[str] | None = None,
                 listing_id: UUID | None = None) -> QuerySet[Booking]:
        """Return the bookings of the landlord's listings, of deleted listings too; listing_id leaves one listing.

        The requests that still wait for an answer come first, in the order they came, then the latest check-in.
        """
        # Only a waiting request has this time; for the rest it is NULL, and they come after by LATEST_FIRST.
        waiting_since = Case(When(Q(status=BookingStatus.PENDING) & ~stale_pending(today), then=F("created_at")))
        bookings = (self._with_listing().filter(listing__owner=user)
                    .order_by(waiting_since.asc(nulls_last=True), *LATEST_FIRST))
        if listing_id:
            # The owner filter stays: another landlord's listing gives nothing.
            bookings = bookings.filter(listing=listing_id)
        return self._with_statuses(bookings, statuses)

    def get(self, booking_id: UUID) -> Booking | None:
        """Return the booking with this pk, or None: what to do then is the service's choice."""
        return self._with_listing().filter(pk=booking_id).first()

    def get_for_update(self, booking_id: UUID) -> Booking | None:
        """Return the booking with this pk and lock its row until the transaction ends, or None."""
        # A second status change of the same booking waits here until this one is saved, and then reads the new
        # status. of=("self",) locks only the booking row, not the listing of the JOIN.
        return self._with_listing().select_for_update(of=("self",)).filter(pk=booking_id).first()

    def has_upcoming(self, listing: Listing, today: date) -> bool:
        """Answer whether the listing has a confirmed stay that has not ended or a request that still waits."""
        return (
            Booking.objects.filter(listing=listing, status__in=STATE_STATUSES[BookingState.ACTIVE])
            .exclude(stay_over(today)).exclude(stale_pending(today))
            .exists()
        )

    def ended_confirmed(self, today: date) -> QuerySet[Booking]:
        """Return the confirmed bookings whose check-out day has come: their stay is over."""
        return Booking.objects.filter(stay_over(today), status=BookingStatus.CONFIRMED)

    def stale_requests(self, today: date) -> QuerySet[Booking]:
        """Return the requests whose check-in day has passed without an answer."""
        return Booking.objects.filter(stale_pending(today))

    def create(self, booking: Booking) -> Booking:
        """Save a new booking."""
        booking.save()
        return booking

    def update(self, booking: Booking, fields: Iterable[str]) -> Booking:
        """Save only these fields of the booking."""
        booking.save(update_fields=list(fields))
        return booking

    @staticmethod
    def _with_listing() -> QuerySet[Booking]:
        """Return the bookings together with their listing."""
        # BookingSerializer reads the title of the listing in the language of the request (listing_title) and the
        # tenant's name (tenant_name), IsBookingParty reads listing.owner_id: the listing and the tenant come in the
        # same query (JOIN), the translations and the reviews (review, can_review) in one more each, not per booking.
        # Booking.objects, not Listing.objects: a booking of a softly deleted listing keeps its listing.
        reviews = Prefetch("reviews", Review.all_objects.all(), to_attr="all_reviews")
        return (Booking.objects.select_related("listing", "tenant").prefetch_related("listing__translations", reviews)
                .order_by(*LATEST_FIRST))

    @staticmethod
    def _with_statuses(bookings: QuerySet[Booking], statuses: Iterable[str] | None) -> QuerySet[Booking]:
        """Leave only these statuses; None leaves all bookings."""
        return bookings if statuses is None else bookings.filter(status__in=statuses)
