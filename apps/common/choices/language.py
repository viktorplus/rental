"""Languages of the texts people read: the same as LANGUAGES in the settings."""

from django.db import models
from django.utils.translation import gettext_lazy as _


class Language(models.TextChoices):
    """Language: the database stores the code on the left, people see the label on the right."""

    RU = "ru", _("Russian")
    EN = "en", _("English")
    DE = "de", _("German")


# The language landlords write their listings in: its text lies in the listing itself.
ORIGINAL_LANGUAGE = Language.RU
TRANSLATION_LANGUAGES = [language for language in Language if language != ORIGINAL_LANGUAGE]
