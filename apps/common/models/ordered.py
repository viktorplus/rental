from django.db import models


class OrderedModel(models.Model):
    # ручной порядок показа (например, объявление «наверх»): меньше — выше
    sort_order = models.PositiveIntegerField("порядок", default=0)

    class Meta:
        abstract = True