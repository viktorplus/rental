"""Listing visit."""

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import BaseModel
from apps.listings.models import Listing
from apps.users.models import User


class ListingVisit(BaseModel):
    """One visit of a listing; the user is optional, the visits go away together with a deleted listing."""

    listing = models.ForeignKey("listings.Listing", on_delete=models.CASCADE, related_name="visits",
                                verbose_name=_("listing"))
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="listing_visits", verbose_name=_("user"))

    class Meta:
        db_table = "listing_views"
        verbose_name = _("Listing visit")
        verbose_name_plural = _("Listing visits")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["-created_at"], name="visit_created_idx"),
        ]

    def __str__(self) -> str:
        # The listing id rather than its title: the title would cost one more query for every row of a list.
        return f"listing {self.listing_id} ({self.created_at:%Y-%m-%d %H:%M})"

    @staticmethod
    def counts(user: User | AnonymousUser, listing: Listing) -> bool:
        """Tell whether a visit of this user is recorded: a logged-in person who does not own the listing.

        The service records the visits of the API by it, and seed creates the demo visits by it.
        """
        return user.is_authenticated and not listing.is_owned_by(user.pk)
