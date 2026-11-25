from apps.common.models.timestamped import TimeStampedModel
from apps.common.models.uuid_model import UUIDModel


class BaseModel(UUIDModel, TimeStampedModel):
    """UUID-ключ + created_at/updated_at — то, что нужно каждой таблице проекта."""

    class Meta:
        abstract = True