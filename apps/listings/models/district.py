"""City district: the third level of the place dictionary."""

from django.db import models
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.common.models import BaseModel


class District(BaseModel):
    """District of a city; the name is unique within its city."""

    name = models.CharField(_("name"), max_length=100)
    city = models.ForeignKey("listings.City", on_delete=models.PROTECT, related_name="districts",
                             verbose_name=_("city"))

    history = HistoricalRecords()

    class Meta:
        db_table = "districts"
        verbose_name = _("District")
        verbose_name_plural = _("Districts")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["city", "name"], name="unique_district_name_per_city"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.city})"
