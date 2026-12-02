"""AI rating of the pair "full address + owner" by the reviews of its listings."""

from django.conf import settings
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.common.models import BaseModel
from apps.reviews.constants import AI_SUMMARY_MAX_LENGTH, MAX_AI_SCORE, MIN_AI_SCORE


class ListingRating(BaseModel):
    """The score and the summary a language model gave to the reviews of the pair "full address + owner".

    Only the rate_listings command writes it; the listing card reads it. It keeps no change history: it is not
    a record people change, the next run of the command computes it again.
    """

    # PROTECT, as in the listing: an address or a user with a rating is not deleted with it.
    address = models.ForeignKey("listings.Address", on_delete=models.PROTECT, related_name="ai_ratings",
                                verbose_name=_("address"))
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="ai_ratings",
                              verbose_name=_("owner"))
    # From MIN_AI_SCORE to MAX_AI_SCORE with exactly one decimal.
    score = models.DecimalField(_("AI score"), max_digits=3, decimal_places=1,
                                validators=[MinValueValidator(MIN_AI_SCORE), MaxValueValidator(MAX_AI_SCORE)])
    summary = models.TextField(_("AI summary"), max_length=AI_SUMMARY_MAX_LENGTH,
                               validators=[MaxLengthValidator(AI_SUMMARY_MAX_LENGTH)])
    model_name = models.CharField(_("model"), max_length=100)
    reviews_count = models.PositiveIntegerField(_("reviews counted"))
    computed_at = models.DateTimeField(_("computed at"))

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
        ]

    def __str__(self) -> str:
        return f"{self.score}/{MAX_AI_SCORE} ({self.address})"
