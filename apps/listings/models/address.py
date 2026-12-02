"""Housing address: street, house, apartment, postal code, city and district."""

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length, Lower
from django.db.models.lookups import Exact
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.common.models import BaseModel
from apps.listings.constants import POSTAL_CODE_LENGTH, POSTAL_CODE_REGEX


class Address(BaseModel):
    """Address: the same address cannot be stored twice, letter case is ignored."""

    street = models.CharField(_("street"), max_length=150)
    house_number = models.CharField(_("house number"), max_length=10)
    # empty means the whole house
    apartment = models.CharField(_("apartment"), max_length=20, blank=True)
    postal_code = models.CharField(
        _("postal code"), max_length=POSTAL_CODE_LENGTH,
        validators=[RegexValidator(POSTAL_CODE_REGEX, format_lazy(_("Postal code must be {length} digits"),
                                                                   length=POSTAL_CODE_LENGTH))],
    )
    city = models.ForeignKey("listings.City", on_delete=models.PROTECT, related_name="addresses",
                             verbose_name=_("city"))
    district = models.ForeignKey("listings.District", on_delete=models.PROTECT, related_name="addresses",
                                 null=True, blank=True, verbose_name=_("district"))

    history = HistoricalRecords()

    class Meta:
        db_table = "addresses"
        verbose_name = _("Address")
        verbose_name_plural = _("Addresses")
        ordering = ["street", "house_number"]
        # The validators give a readable error text; the CHECKs keep a wrong row out of the database even when
        # the write goes past the model checks. The digits-only rule stays a validator: SQLite has no REGEXP.
        constraints = [
            models.CheckConstraint(condition=Exact(Length("postal_code"), POSTAL_CODE_LENGTH),
                                   name="address_postal_code_length"),
            models.CheckConstraint(condition=~Q(street=""), name="address_street_not_empty"),
            models.CheckConstraint(condition=~Q(house_number=""), name="address_house_number_not_empty"),
            models.UniqueConstraint("city", "postal_code", Lower("street"), Lower("house_number"), Lower("apartment"),
                                    name="unique_address", violation_error_message=_("Address already exists")),
        ]

    def __str__(self) -> str:
        apartment = f", apt. {self.apartment}" if self.apartment else ""
        return f"{self.street} {self.house_number}{apartment}, {self.postal_code} {self.city}"

    def clean(self) -> None:
        """Check what one table row cannot check: the district must belong to the city of the address."""
        super().clean()
        if self.district_id and self.city_id and self.district.city_id != self.city_id:
            raise ValidationError({"district": _("District belongs to another city")})
