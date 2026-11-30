"""Federal land: the top level of the place dictionary."""

from django.db import models
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.common.models import BaseModel


class Land(BaseModel):
    """Federal land of Germany; the name is unique."""

    name = models.CharField(_("name"), max_length=100, unique=True)

    history = HistoricalRecords()

    class Meta:
        db_table = "lands"
        verbose_name = _("Land")
        verbose_name_plural = _("Lands")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name
