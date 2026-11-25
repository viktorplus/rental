import uuid

from django.db import models


class UUIDModel(models.Model):
    """Первичный ключ — UUID вместо 1, 2, 3: по id в URL нельзя перебрать чужие записи
    и узнать, сколько их всего."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        # abstract: своей таблицы нет, поля переходят в таблицы наследников
        abstract = True