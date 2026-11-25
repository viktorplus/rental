# Абстрактные модели: своих таблиц нет, миграций у приложения common тоже нет.
# Импорт короткий: from apps.common.models import BaseModel
from apps.common.models.base import BaseModel
from apps.common.models.ordered import OrderedModel
from apps.common.models.soft_delete import SoftDeleteModel
from apps.common.models.timestamped import TimeStampedModel
from apps.common.models.uuid_model import UUIDModel

__all__ = ["BaseModel", "OrderedModel", "SoftDeleteModel", "TimeStampedModel", "UUIDModel"]