"""Base abstract model of the project."""

from apps.common.models.timestamped import TimeStampedModel
from apps.common.models.uuid_model import UUIDModel


class BaseModel(UUIDModel, TimeStampedModel):
    """Base of every table in the project: a UUID key plus creation and update dates."""

    class Meta:
        abstract = True
