"""City: the second level of the place dictionary."""

from django.db import models
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.common.models import BaseModel


class City(BaseModel):
    """City in a land; the name is unique within its land."""

    name = models.CharField(_("name"), max_length=100)
    land = models.ForeignKey("listings.Land", on_delete=models.PROTECT, related_name="cities",
                             verbose_name=_("land"))

    history = HistoricalRecords()

    class Meta:
        db_table = "cities"
        verbose_name = _("City")
        verbose_name_plural = _("Cities")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["land", "name"], name="unique_city_name_per_land"),
        ]

    def __str__(self) -> str:
        return self.name
