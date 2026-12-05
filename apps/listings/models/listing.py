"""Housing listing."""

import hashlib
from typing import TYPE_CHECKING, Union
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.common.models import BaseModel, OrderedModel, SoftDeleteModel
from apps.listings.choices import HousingType
from apps.listings.constants import (
    DEFAULT_MAX_GUESTS,
    DESCRIPTION_MAX_LENGTH,
    MAX_GUESTS,
    MAX_ROOMS,
    MIN_GUESTS,
    MIN_PRICE,
    MIN_ROOMS,
    TITLE_MAX_LENGTH,
)
from apps.users.constants import LANDLORD_PERMISSION

if TYPE_CHECKING:
    from apps.listings.models.translation import ListingTranslation


class Listing(BaseModel, SoftDeleteModel, OrderedModel):
    """Listing: housing at an address that the owner rents out by the night; deleted softly."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="listings",
                              verbose_name=_("owner"))
    address = models.ForeignKey("listings.Address", on_delete=models.PROTECT, related_name="listings",
                                verbose_name=_("address"))
    title = models.CharField(_("title"), max_length=TITLE_MAX_LENGTH)
    # max_length of a TextField only reaches forms and serializers: the model checks the length with
    # the validator, the database with the CHECK below.
    description = models.TextField(_("description"), max_length=DESCRIPTION_MAX_LENGTH,
                                   validators=[MaxLengthValidator(DESCRIPTION_MAX_LENGTH)])
    price = models.DecimalField(_("price per night, EUR"), max_digits=8, decimal_places=2,
                                validators=[MinValueValidator(MIN_PRICE)])
    rooms = models.PositiveSmallIntegerField(_("rooms"),
                                             validators=[MinValueValidator(MIN_ROOMS), MaxValueValidator(MAX_ROOMS)])
    max_guests = models.PositiveSmallIntegerField(_("max guests"), default=DEFAULT_MAX_GUESTS,
                                                  validators=[MinValueValidator(MIN_GUESTS),
                                                              MaxValueValidator(MAX_GUESTS)])
    housing_type = models.CharField(_("housing type"), max_length=20, choices=HousingType)
    is_active = models.BooleanField(_("active"), default=True)
    # The last failure of the model on the translation of the listing: translate_listings sends it again only after
    # AI_RETRY_HOURS. Not a change of the listing: no form shows it, the history does not keep it.
    translation_failed_at = models.DateTimeField(_("translation failed at"), null=True, blank=True, editable=False)

    history = HistoricalRecords(excluded_fields=["translation_failed_at"])

    class Meta:
        db_table = "listings"
        verbose_name = _("Listing")
        verbose_name_plural = _("Listings")
        ordering = ["sort_order", "-created_at"]
        # Every rule stands twice: the field validator gives a readable error text, the CHECK in the database
        # lets no wrong row through even when the write goes past the model checks.
        constraints = [
            models.CheckConstraint(condition=Q(price__gt=0), name="listing_price_positive"),
            models.CheckConstraint(condition=Q(rooms__gte=MIN_ROOMS, rooms__lte=MAX_ROOMS),
                                   name="listing_rooms_range"),
            models.CheckConstraint(condition=Q(max_guests__gte=MIN_GUESTS, max_guests__lte=MAX_GUESTS),
                                   name="listing_max_guests_range"),
            models.CheckConstraint(condition=Q(housing_type__in=HousingType.values),
                                   name="listing_housing_type_valid"),
            models.CheckConstraint(condition=LessThanOrEqual(Length("description"), DESCRIPTION_MAX_LENGTH),
                                   name="listing_description_max_length"),
            # One live listing per address: for deleted ones the Case expression gives NULL,
            # and NULLs are not compared in UNIQUE.
            models.UniqueConstraint(F("address"), Case(When(deleted_at__isnull=True, then=Value(1))),
                                    name="unique_live_listing_address",
                                    violation_error_message=_("A live listing at this address already exists")),
        ]
        # Search shows active listings only, so is_active comes first in every search index.
        indexes = [
            models.Index(fields=["is_active", "price", "rooms"], name="listing_price_rooms_idx"),
            models.Index(fields=["is_active", "housing_type", "price"], name="listing_type_price_idx"),
            models.Index(fields=["is_active", "-created_at"], name="listing_created_idx"),
        ]

    def __str__(self) -> str:
        return self.title

    def is_owned_by(self, user_id: UUID | None) -> bool:
        """Tell whether the user with this id owns the listing; no id (not logged in) owns nothing.

        The one comparison of a person with the owner: permissions, serializers, the booking rule and the history
        all call it.
        """
        return user_id is not None and user_id == self.owner_id

    @property
    def localized(self) -> Union["Listing", "ListingTranslation"]:
        """What holds the title and the description in the language of the request: a translation or the listing."""
        # all() and not get(): the repositories have loaded the translations of the whole page.
        language = get_language()
        return next((item for item in self.translations.all()
                     if item.language == language and not self.is_outdated(item)), self)

    def is_outdated(self, translation: "ListingTranslation") -> bool:
        """Tell whether a machine wrote the translation from an older text: it is not shown and is written again."""
        return translation.is_machine and translation.source_hash != self.text_hash()

    def text_hash(self) -> str:
        """Return the hash of the original text; up_to_date() counts the same one in the database."""
        return hashlib.sha256(f"{self.title}\n{self.description}".encode()).hexdigest()

    def clean(self) -> None:
        """Check the owner of a new listing and a new owner of a saved one: they must have the landlord permission."""
        super().clean()
        # The permission is checked, not the group name; a partial object (no owner yet) is not checked. A saved
        # listing whose owner has lost the role stays valid while its owner stays the same.
        if self.owner_id and self._owner_is_new() and not self.owner.has_perm(LANDLORD_PERMISSION):
            raise ValidationError({"owner": _("Only a landlord can own a listing")})

    def _owner_is_new(self) -> bool:
        """Tell whether the listing is new or gets another owner; the saved owner takes one query."""
        return self._state.adding or not Listing.all_objects.filter(pk=self.pk, owner_id=self.owner_id).exists()
