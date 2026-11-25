from django.db import models


class TimeStampedModel(models.Model):
    # auto_now_add — время ставится один раз, при создании; auto_now — при каждом save()
    created_at = models.DateTimeField("создано", auto_now_add=True)
    updated_at = models.DateTimeField("изменено", auto_now=True)

    class Meta:
        abstract = True