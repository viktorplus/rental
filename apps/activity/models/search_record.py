from django.conf import settings
from django.db import models

from apps.common.models import BaseModel


class SearchRecord(BaseModel):
    """Одна строка — один поиск с параметром search. Таблица только растёт, читается редко
    (популярные запросы), поэтому индексов сверх индекса на user нет: каждый индекс замедлял бы запись."""

    keyword = models.CharField("ключевое слово", max_length=255)
    # null — поиск без входа. SET_NULL: удалили пользователя — его запросы остаются в истории анонимными.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="search_records", verbose_name="пользователь")

    class Meta:
        db_table = "search_queries"
        verbose_name = "поисковый запрос"
        verbose_name_plural = "поисковые запросы"
        ordering = ["-created_at"]

    def __str__(self):
        return self.keyword