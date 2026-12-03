"""Database queries for reviews."""

from collections.abc import Iterable
from uuid import UUID

from django.db.models import OuterRef, QuerySet

from apps.bookings.models import Booking
from apps.reviews.models import Review


class ReviewRepository:
    """Queries for reviews: it knows the ORM, but neither HTTP nor the rules of the project."""

    def get(self, review_id: UUID) -> Review | None:
        """Return the live review with this pk, or None."""
        # IsReviewAuthor reads booking.tenant_id, the window check booking.end_date: the booking comes in the same
        # query.
        return Review.objects.select_related("booking").filter(pk=review_id).first()

    def get_for_update(self, review_id: UUID) -> Review | None:
        """Return the live review with this pk and lock its row until the transaction ends, or None."""
        # Works only inside transaction.atomic(); SQLite has no row locks and ignores it.
        return Review.objects.select_related("booking").select_for_update(of=("self",)).filter(pk=review_id).first()

    def live_exists(self, booking: Booking) -> bool:
        """Answer whether the booking already has a live review; a deleted one does not count."""
        return Review.objects.filter(booking=booking).exists()

    def of_pair(self, address_id: UUID | OuterRef, owner_id: UUID | OuterRef) -> QuerySet[Review]:
        """Return the live reviews of every listing of this owner at this address, deleted listings too.

        The ids may be OuterRef(...): the catalog counts the reviews of each listing with this queryset.
        """
        # A join does not apply the default manager of Listing: the bookings of deleted listings are found too.
        return Review.objects.filter(booking__listing__address_id=address_id, booking__listing__owner_id=owner_id)

    def for_pair(self, address_id: UUID, owner_id: UUID) -> QuerySet[Review]:
        """Return the live reviews of the pair "full address + owner" for a response, the newest first."""
        # ReviewSerializer reads booking.tenant.first_name and booking.listing_id: the booking and its tenant come
        # in the same query (JOIN), not in a query per review.
        return self.of_pair(address_id, owner_id).select_related("booking__tenant")

    def ratings_for_pair(self, address_id: UUID, owner_id: UUID) -> list[int]:
        """Return the ratings of the live reviews of the pair in one query."""
        return list(self.of_pair(address_id, owner_id).values_list("rating", flat=True))

    def create(self, review: Review) -> Review:
        """Save a new review."""
        review.save()
        return review

    def update(self, review: Review, fields: Iterable[str]) -> Review:
        """Save only these fields of the review."""
        review.save(update_fields=list(fields))
        return review

    def soft_delete(self, review: Review, by_moderator: bool = False) -> None:
        """Mark the review deleted: the row stays with deleted_at, Review.objects no longer returns it."""
        review.deleted_by_moderator = by_moderator
        review.delete()
