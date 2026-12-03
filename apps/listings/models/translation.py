"""A translation of a listing."""

import hashlib

from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models import Q, Value
from django.db.models.functions import SHA256, Concat, Length
from django.db.models.lookups import LessThanOrEqual
from django.utils.translation import gettext_lazy as _

from apps.common.choices import TRANSLATION_LANGUAGES
from apps.common.models import BaseModel
from apps.listings.constants import DESCRIPTION_MAX_LENGTH, TITLE_MAX_LENGTH


def up_to_date() -> Q:
    """Keep the translations that are shown: Listing.is_outdated() as a condition of a query."""
    original = Concat("listing__title", Value("\n"), "listing__description", output_field=models.TextField())
    return Q(is_machine=False) | Q(source_hash=SHA256(original))


class ListingTranslation(BaseModel):
    """The title and the description of a listing in one more language; the original text lies in the listing.

    A machine translation follows the original: the translate_listings command writes it again when the original has
    changed. A text of the owner is never changed by the command.
    """

    listing = models.ForeignKey("listings.Listing", on_delete=models.CASCADE, related_name="translations",
                                verbose_name=_("listing"))
    language = models.CharField(_("language"), max_length=2,
                                choices=[(language.value, language.label) for language in TRANSLATION_LANGUAGES])
    title = models.CharField(_("title"), max_length=TITLE_MAX_LENGTH)
    description = models.TextField(_("description"), max_length=DESCRIPTION_MAX_LENGTH,
                                   validators=[MaxLengthValidator(DESCRIPTION_MAX_LENGTH)])
    is_machine = models.BooleanField(_("machine translation"), default=False)
    # Listing.text_hash() of the original a machine translation was made from; empty for a text of the owner.
    source_hash = models.CharField(_("hash of the original"), max_length=hashlib.sha256().digest_size * 2, blank=True)

    class Meta:
        db_table = "listing_translations"
        verbose_name = _("Listing translation")
        verbose_name_plural = _("Listing translations")
        ordering = ["language"]
        constraints = [
            models.UniqueConstraint(fields=["listing", "language"], name="unique_listing_translation"),
            models.CheckConstraint(condition=Q(language__in=[language.value for language in TRANSLATION_LANGUAGES]),
                                   name="listing_translation_language_valid"),
            models.CheckConstraint(condition=LessThanOrEqual(Length("description"), DESCRIPTION_MAX_LENGTH),
                                   name="listing_translation_description_max_length"),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.language})"
