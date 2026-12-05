"""Archive of the listing visits recorded one row per visit, before the visits became pairs."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import BaseModel


class ListingVisitArchive(BaseModel):
    """One visit as it was recorded before the pairs: kept as it was, no code writes here any more.

    The rows go away only with their listing (CASCADE), and the user becomes empty when the user is deleted.
    """

    listing = models.ForeignKey("listings.Listing", on_delete=models.CASCADE, related_name="archived_visits",
                                verbose_name=_("listing"))
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="archived_visits", verbose_name=_("user"))

    class Meta:
        db_table = "listing_views"
        verbose_name = _("Archived listing visit")
        verbose_name_plural = _("Archived listing visits")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["-created_at"], name="visit_created_idx"),
        ]

    def __str__(self) -> str:
        # The listing id rather than its title: the title would cost one more query for every row of a list.
        return f"listing {self.listing_id} ({self.created_at:%Y-%m-%d %H:%M})"
