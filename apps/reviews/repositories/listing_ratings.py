"""Database queries for the AI rating of the pairs "full address + owner"."""

from datetime import datetime
from uuid import UUID

from django.db.models import Exists, F, OuterRef, Q, QuerySet, Subquery

from apps.reviews.models import ListingRating, ListingRatingSummary, Review
from apps.reviews.repositories.reviews import ReviewRepository


class ListingRatingRepository:
    """Queries for the AI rating; which reviews belong to a pair decides ReviewRepository.of_pair."""

    def __init__(self, reviews: ReviewRepository | None = None) -> None:
        self.reviews = reviews or ReviewRepository()

    def of_pair(self, address_id: UUID, owner_id: UUID) -> ListingRating | None:
        """Return the rating of the pair, or None when the pair was never rated."""
        return ListingRating.objects.filter(address_id=address_id, owner_id=owner_id).first()

    def pairs_to_rate(self, failed_before: datetime) -> list[tuple[UUID, UUID]]:
        """Return (address_id, owner_id) of the pairs with live reviews to rate: unrated ones first, then the oldest.

        A rated pair comes back only when a review of it was created, edited or deleted after its reviews were read
        (a deletion changes updated_at of the review too); a pair the model failed on comes back only if that was
        before failed_before. With a daily limit of the model each run goes on where the previous one stopped.
        """
        rating = ListingRating.objects.filter(address_id=OuterRef("booking__listing__address_id"),
                                              owner_id=OuterRef("booking__listing__owner_id"))
        # all_objects: a softly deleted review counts as a change too.
        changed = Review.all_objects.filter(booking__listing__address_id=OuterRef("booking__listing__address_id"),
                                            booking__listing__owner_id=OuterRef("booking__listing__owner_id"),
                                            updated_at__gt=OuterRef("rated_at"))
        # A pair has several reviews: distinct() leaves one row; order_by() replaces the ordering of Review, which
        # would otherwise add created_at to SELECT DISTINCT.
        pairs = (Review.objects.annotate(rated_at=Subquery(rating.values("computed_at")[:1]),
                                         failed_at=Subquery(rating.values("failed_at")[:1]))
                 .filter(Q(rated_at__isnull=True) | Exists(changed))
                 .filter(Q(failed_at__isnull=True) | Q(failed_at__lt=failed_before))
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
