from django.db import models

from apps.common.models import BaseModel


class District(BaseModel):
    """Район города: в задании поиск «по городу или району»."""

    name = models.CharField("название", max_length=100)
    city = models.ForeignKey("listings.City", on_delete=models.PROTECT, related_name="districts",
                             verbose_name="город")

    class Meta:
        db_table = "districts"
        verbose_name = "район"
        verbose_name_plural = "районы"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["city", "name"], name="unique_district_name_per_city"),
        ]

    def __str__(self):
        return f"{self.name} ({self.city})"