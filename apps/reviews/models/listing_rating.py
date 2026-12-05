"""AI rating of the pair "full address + owner" by the reviews of its listings."""

from django.conf import settings
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from apps.common.choices import Language
from apps.common.models import BaseModel
from apps.reviews.constants import AI_SUMMARY_MAX_LENGTH, MAX_AI_SCORE, MIN_AI_SCORE


class ListingRating(BaseModel):
    """The score a language model gave to the reviews of the pair "full address + owner"; its summaries explain it.

    Only the rate_listings command writes it; the listing card reads it. It keeps no change history: it is not
    a record people change, the next run of the command computes it again. A pair on which the model has failed
    keeps failed_at; a pair never rated then has a row with the failure only, and the card shows no rating.
    """

    # PROTECT, as in the listing: an address or a user with a rating is not deleted with it.
    address = models.ForeignKey("listings.Address", on_delete=models.PROTECT, related_name="ai_ratings",
                                verbose_name=_("address"))
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="ai_ratings",
                              verbose_name=_("owner"))
    # From MIN_AI_SCORE to MAX_AI_SCORE with exactly one decimal.
    score = models.DecimalField(_("AI score"), max_digits=3, decimal_places=1, null=True, blank=True,
                                validators=[MinValueValidator(MIN_AI_SCORE), MaxValueValidator(MAX_AI_SCORE)])
    model_name = models.CharField(_("model"), max_length=100)
    reviews_count = models.PositiveIntegerField(_("reviews counted"), null=True, blank=True)
    # When the reviews of the score were read: a review created, edited or deleted later sends the pair again.
    computed_at = models.DateTimeField(_("computed at"), null=True, blank=True)
    # The last failure of the model on the pair; the pair is sent again only after AI_RETRY_HOURS.
    failed_at = models.DateTimeField(_("failed at"), null=True, blank=True)

    class Meta:
        db_table = "listing_ratings"
        verbose_name = _("AI rating")
        verbose_name_plural = _("AI ratings")
        ordering = ["-computed_at"]
        constraints = [
            # One row per pair: a new run of the command updates it.
            models.UniqueConstraint(fields=["address", "owner"], name="unique_listing_rating_pair"),
            models.CheckConstraint(condition=Q(score__gte=MIN_AI_SCORE, score__lte=MAX_AI_SCORE),
                                   name="listing_rating_score_range"),
            # A row is a whole result, or only a failure of a pair never rated.
            models.CheckConstraint(
                condition=Q(score__isnull=False, reviews_count__isnull=False, computed_at__isnull=False)
                | Q(score__isnull=True, reviews_count__isnull=True, computed_at__isnull=True, failed_at__isnull=False),
                name="listing_rating_result_or_failure",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.score}/{MAX_AI_SCORE} ({self.address})"

    @property
    def summary(self) -> str | None:
        """The summary in the language of the request; None when the model has not written one in it."""
        return self.summaries.filter(language=get_language()).values_list("text", flat=True).first()


class ListingRatingSummary(BaseModel):
    """The summary of an AI rating in one language; a run of the command writes all of them anew."""

    rating = models.ForeignKey(ListingRating, on_delete=models.CASCADE, related_name="summaries",
                               verbose_name=_("AI rating"))
    language = models.CharField(_("language"), max_length=2, choices=Language)
    text = models.TextField(_("AI summary"), max_length=AI_SUMMARY_MAX_LENGTH,
                            validators=[MaxLengthValidator(AI_SUMMARY_MAX_LENGTH)])

    class Meta:
        db_table = "listing_rating_summaries"
        verbose_name = _("AI summary")
        verbose_name_plural = _("AI summaries")
        ordering = ["language"]
        constraints = [
            models.UniqueConstraint(fields=["rating", "language"], name="unique_listing_rating_summary"),
            models.CheckConstraint(condition=Q(language__in=Language.values),
                                   name="listing_rating_summary_language_valid"),
        ]

    def __str__(self) -> str:
        return f"{self.text} ({self.language})"
