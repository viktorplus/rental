from django.db import models

from apps.common.models import BaseModel


class City(BaseModel):
    name = models.CharField("название", max_length=100)
    land = models.ForeignKey("listings.Land", on_delete=models.PROTECT, related_name="cities",
                             verbose_name="земля")

    class Meta:
        db_table = "cities"
        verbose_name = "город"
        verbose_name_plural = "города"
        ordering = ["name"]
        constraints = [
            # Одинаковые названия городов бывают в разных землях, но в одной земле — один такой город.
            # Ограничение в базе срабатывает при любом способе записи: API, админка, seed, shell.
            models.UniqueConstraint(fields=["land", "name"], name="unique_city_name_per_land"),
        ]

    def __str__(self):
        return self.name