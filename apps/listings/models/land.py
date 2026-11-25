from django.db import models

from apps.common.models import BaseModel


class Land(BaseModel):
    """Федеральная земля (Bundesland): Bayern, Berlin, Hessen..."""

    name = models.CharField("название", max_length=100, unique=True)

    class Meta:
        db_table = "lands"
        verbose_name = "земля"
        verbose_name_plural = "земли"
        ordering = ["name"]

    def __str__(self):
        return self.name