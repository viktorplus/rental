from apps.common.models.timestamped import TimeStampedModel
from apps.common.models.uuid_model import UUIDModel


class BaseModel(UUIDModel, TimeStampedModel):
    class Meta:
        abstract = True
