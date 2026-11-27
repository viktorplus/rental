"""Housing address: street, house, apartment, postal code, city and district."""

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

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
        validators=[RegexValidator(POSTAL_CODE_REGEX, _("Postal code must be 5 digits"))],
    )
    city = models.ForeignKey("listings.City", on_delete=models.PROTECT, related_name="addresses",
                             verbose_name=_("city"))
    district = models.ForeignKey("listings.District", on_delete=models.PROTECT, related_name="addresses",
                                 null=True, blank=True, verbose_name=_("district"))

    class Meta:
        db_table = "addresses"
        verbose_name = _("Address")
        verbose_name_plural = _("Addresses")
        ordering = ["street", "house_number"]
        constraints = [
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
