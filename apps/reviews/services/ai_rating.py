"""AI rating of the pairs "full address + owner": their reviews go to a language model, a score and a summary come back.

The network is only in the client (GeminiRatingClient); here the request is built, the answer checked and saved.
"""

import json
import logging
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

from django.utils import timezone

from apps.listings.models import Listing
from apps.reviews.constants import AI_FREQUENCY_MONTHS, AI_SUMMARY_MAX_LENGTH, MAX_AI_SCORE, MIN_AI_SCORE
from apps.reviews.models import ListingRating, Review
from apps.reviews.repositories import ListingRatingRepository
from apps.reviews.services.reviews import summarize_ratings

logger = logging.getLogger(__name__)


class RatingError(Exception):
    """The model did not answer or answered outside the contract: the pair is skipped, the run goes on."""


class RatingQuotaExceeded(RatingError):
    """The daily limit of the model is used up: the run stops, the other pairs wait for the next run."""


@dataclass(frozen=True)
class RatingResult:
    """A checked answer of the model."""

    score: Decimal
    summary: str


class RatingClient(Protocol):
    """What the service needs from a model: its name and a JSON text answer to a request."""

    model_name: str

    def rate(self, payload: dict[str, Any]) -> str:
        """Send the request and return the text of the answer; raise RatingError or RatingQuotaExceeded."""
        ...


def parse_rating(text: str) -> RatingResult:
    """Check the answer strictly: the model gets the answer schema, but nothing makes it keep to it."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RatingError(f"answer is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RatingError("answer is not a JSON object")
    score, summary = data.get("score"), data.get("summary")
    # bool is an int in Python (True == 1), so it is excluded by name; NaN fails the comparison.
    if isinstance(score, bool) or not isinstance(score, int | float) or not MIN_AI_SCORE <= score <= MAX_AI_SCORE:
        raise RatingError(f"score is not a number from {MIN_AI_SCORE} to {MAX_AI_SCORE}")
    if not isinstance(summary, str) or not summary.strip():
        raise RatingError("summary is not a non-empty string")
    # Decimal from str: Decimal(7.46) would keep the binary error of the float.
    score = Decimal(str(score)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return RatingResult(score, summary.strip()[:AI_SUMMARY_MAX_LENGTH])


def last_months(today: date, count: int) -> list[str]:
    """Return the last count months up to today as "YYYY-MM", the oldest first."""
    current = today.year * 12 + today.month - 1
    return [f"{index // 12:04d}-{index % 12 + 1:02d}" for index in range(current - count + 1, current + 1)]


def build_payload(reviews: Iterable[Review], today: date) -> dict[str, Any]:
    """Build the request about one pair from its reviews (with their bookings): no database, no network.

    Only what the score needs leaves the project: stars, texts and dates; no names, emails or ids of people.
    """
    reviews = sorted(reviews, key=lambda review: review.created_at)
    days = [timezone.localdate(review.created_at) for review in reviews]
    summary = summarize_ratings([review.rating for review in reviews])
    per_month = Counter(day.strftime("%Y-%m") for day in days)
    return {
        "today": today.isoformat(),
        "reviews_count": summary["count"],
        "distribution": summary["distribution"],
        "median": summary["median"],
        "first_review": days[0].isoformat() if days else None,
        "last_review": days[-1].isoformat() if days else None,
        # Many reviews in a few days are suspicious, a steady flow is a good sign.
        "reviews_per_month": {month: per_month[month] for month in last_months(today, AI_FREQUENCY_MONTHS)},
        "reviews": [
            {"stars": review.rating, "text": review.comment, "date": day.isoformat(),
             "stay": [review.booking.start_date.isoformat(), review.booking.end_date.isoformat()]}
            for review, day in zip(reviews, days, strict=True)
        ],
    }


class AiRatingService:
    """Rates the pairs through a model client and reads the stored rating of a listing."""

    def __init__(self, repository: ListingRatingRepository | None = None) -> None:
        self.repository = repository or ListingRatingRepository()

    def rating_of(self, listing: Listing) -> ListingRating | None:
        """Return the rating of the pair of the listing, or None when the pair was never rated."""
        return self.repository.of_pair(listing.address_id, listing.owner_id)

    def delete_unreviewed(self) -> int:
        """Delete the ratings of pairs left without live reviews and return how many: such a pair shows no rating.

        No model is needed for it, so it runs before the rating and without a model key too.
        """
        deleted = self.repository.delete_without_reviews()
        if deleted:
            logger.info("AI rating deleted for %s pairs without reviews", deleted)
        return deleted

    def rate_all(self, client: RatingClient) -> tuple[int, int, int]:
        """Rate every pair with reviews; return (rated, skipped, left for the next run).

        A failure on one pair is logged and the next pair goes on; the used up daily limit stops the run.
        """
        rated = skipped = 0
        today = timezone.localdate()
        pairs = self.repository.pairs_to_rate()
        for index, (address_id, owner_id) in enumerate(pairs):
            reviews = list(self.repository.reviews_of_pair(address_id, owner_id))
            try:
                result = parse_rating(client.rate(build_payload(reviews, today)))
            except RatingQuotaExceeded as exc:
                left = len(pairs) - index
                logger.warning("AI rating stopped, %s pairs left for the next run: %s", left, exc)
                return rated, skipped, left
            except RatingError as exc:
                skipped += 1
                logger.warning("AI rating skipped for address %s, owner %s: %s", address_id, owner_id, exc)
                continue
            rating = (self.repository.of_pair(address_id, owner_id)
                      or ListingRating(address_id=address_id, owner_id=owner_id))
            rating.score, rating.summary = result.score, result.summary
            rating.model_name, rating.reviews_count, rating.computed_at = (client.model_name, len(reviews),
                                                                           timezone.now())
            rating.full_clean()
            self.repository.save(rating)
            rated += 1
            logger.info("AI rating %s saved for address %s, owner %s", result.score, address_id, owner_id)
        return rated, skipped, 0
