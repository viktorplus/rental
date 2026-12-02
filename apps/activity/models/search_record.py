"""Search query."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.activity.constants import KEYWORD_MAX_LENGTH
from apps.common.models import BaseModel


class SearchRecord(BaseModel):
    """One search query; the user is optional and becomes empty after the user is deleted."""

    keyword = models.CharField(_("keyword"), max_length=KEYWORD_MAX_LENGTH)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="search_records", verbose_name=_("user"))

    class Meta:
        db_table = "search_queries"
        verbose_name = _("Search record")
        verbose_name_plural = _("Search records")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["keyword"], name="search_keyword_idx"),
            models.Index(fields=["-created_at"], name="search_created_idx"),
        ]

    def __str__(self) -> str:
        return self.keyword
