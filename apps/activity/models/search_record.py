from django.conf import settings
from django.db import models

from apps.common.models import BaseModel


class SearchRecord(BaseModel):
    keyword = models.CharField("ключевое слово", max_length=255)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="search_records", verbose_name="пользователь")

    class Meta:
        db_table = "search_queries"
        verbose_name = "поисковый запрос"
        verbose_name_plural = "поисковые запросы"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["keyword"], name="search_keyword_idx"),
            models.Index(fields=["-created_at"], name="search_created_idx"),
        ]

    def __str__(self):
        return self.keyword
