from django.conf import settings
from django.db import models

from apps.common.models import BaseModel


class ListingVisit(BaseModel):
    listing = models.ForeignKey("listings.Listing", on_delete=models.CASCADE, related_name="visits",
                                verbose_name="объявление")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="listing_visits", verbose_name="пользователь")

    class Meta:
        db_table = "listing_views"
        verbose_name = "просмотр объявления"
        verbose_name_plural = "просмотры объявлений"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["-created_at"], name="visit_created_idx"),
        ]

    def __str__(self):
        return f"{self.listing} ({self.created_at:%Y-%m-%d %H:%M})"
