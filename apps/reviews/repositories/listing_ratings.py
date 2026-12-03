"""Database queries for the AI rating of the pairs "full address + owner"."""

from uuid import UUID

from django.db.models import Exists, F, OuterRef, QuerySet, Subquery

from apps.reviews.models import ListingRating, ListingRatingSummary, Review
from apps.reviews.repositories.reviews import ReviewRepository


class ListingRatingRepository:
    """Queries for the AI rating; which reviews belong to a pair decides ReviewRepository.of_pair."""

    def __init__(self, reviews: ReviewRepository | None = None) -> None:
        self.reviews = reviews or ReviewRepository()

    def of_pair(self, address_id: UUID, owner_id: UUID) -> ListingRating | None:
        """Return the rating of the pair, or None when the pair was never rated."""
        return ListingRating.objects.filter(address_id=address_id, owner_id=owner_id).first()

    def pairs_to_rate(self) -> list[tuple[UUID, UUID]]:
        """Return (address_id, owner_id) of every pair with live reviews: unrated ones first, then the oldest rated.

        With a daily limit of the model each run goes on where the previous one stopped.
        """
        rated_at = Subquery(ListingRating.objects.filter(
            address_id=OuterRef("booking__listing__address_id"), owner_id=OuterRef("booking__listing__owner_id"),
        ).values("computed_at")[:1])
        # A pair has several reviews: distinct() leaves one row; order_by() replaces the ordering of Review, which
        # would otherwise add created_at to SELECT DISTINCT.
        pairs = (Review.objects.annotate(rated_at=rated_at)
                 .values_list("booking__listing__address_id", "booking__listing__owner_id")
                 .order_by(F("rated_at").asc(nulls_first=True), "booking__listing__address_id",
                           "booking__listing__owner_id")
                 .distinct())
        return list(pairs)

    def delete_without_reviews(self) -> int:
        """Delete the ratings of the pairs that have no live reviews any more; return how many were deleted."""
        reviews = self.reviews.of_pair(OuterRef("address_id"), OuterRef("owner_id"))
        # The whole number of deleted rows counts the summaries too.
        _rows, by_model = ListingRating.objects.filter(~Exists(reviews)).delete()
        return by_model.get(ListingRating._meta.label, 0)

    def reviews_of_pair(self, address_id: UUID, owner_id: UUID) -> QuerySet[Review]:
        """Return the live reviews of the pair with their bookings: the stay dates go into the request."""
        return self.reviews.of_pair(address_id, owner_id).select_related("booking")

    def save(self, rating: ListingRating) -> ListingRating:
        """Save a new or a changed rating."""
        rating.save()
        return rating

    def delete_summaries(self, rating: ListingRating) -> None:
        """Delete the summaries of the rating: the new ones take their place."""
        rating.summaries.all().delete()

    def save_summary(self, summary: ListingRatingSummary) -> ListingRatingSummary:
        """Save a new summary."""
        summary.save()
        return summary
