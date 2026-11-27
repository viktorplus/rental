"""Abstract model with a manual sort order field."""

from django.db import models
from django.utils.translation import gettext_lazy as _


class OrderedModel(models.Model):
    """Adds the sort_order field: the smaller the number, the higher the record in a list."""

    sort_order = models.PositiveIntegerField(_("sort order"), default=0)

    class Meta:
        abstract = True
