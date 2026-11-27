"""Abstract model with a UUID primary key."""

import uuid

from django.db import models


class UUIDModel(models.Model):
    """Replaces the numeric id with a random UUID: one record's number does not reveal its neighbours."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True
