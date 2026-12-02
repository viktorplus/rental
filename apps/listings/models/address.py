"""Housing address: street, house, apartment, postal code, city and district."""

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length, Lower
from django.db.models.lookups import Exact
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.common.models import BaseModel
from apps.listings.constants import (
    COORDINATE_DECIMAL_PLACES,
    MAX_LATITUDE,
    MAX_LONGITUDE,
    POSTAL_CODE_LENGTH,
    POSTAL_CODE_REGEX,
)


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
    # Set by the geocoder after the address is saved (ADR: coordinates through Nominatim), never by a client:
    # empty while the address is not found, the service is off or the network failed.
    latitude = models.DecimalField(_("latitude"), max_digits=COORDINATE_DECIMAL_PLACES + 2,
                                   decimal_places=COORDINATE_DECIMAL_PLACES, null=True, blank=True,
                                   validators=[MinValueValidator(-MAX_LATITUDE), MaxValueValidator(MAX_LATITUDE)])
    longitude = models.DecimalField(_("longitude"), max_digits=COORDINATE_DECIMAL_PLACES + 3,
                                    decimal_places=COORDINATE_DECIMAL_PLACES, null=True, blank=True,
                                    validators=[MinValueValidator(-MAX_LONGITUDE), MaxValueValidator(MAX_LONGITUDE)])

    # The admin shows them read-only: only the geocoder writes them.
    GUARDED_FIELDS = ("latitude", "longitude")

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
            # Both coordinates or none, each within its range. isnull=False is written out: a comparison with NULL
            # is unknown, and a CHECK lets an unknown row in.
            models.CheckConstraint(
                condition=Q(latitude__isnull=True, longitude__isnull=True)
                | Q(latitude__isnull=False, longitude__isnull=False,
                    latitude__gte=-MAX_LATITUDE, latitude__lte=MAX_LATITUDE,
                    longitude__gte=-MAX_LONGITUDE, longitude__lte=MAX_LONGITUDE),
                name="address_coordinates_valid"),
        ]

    def __str__(self) -> str:
        apartment = f", apt. {self.apartment}" if self.apartment else ""
        return f"{self.street} {self.house_number}{apartment}, {self.postal_code} {self.city}"

    def clean(self) -> None:
        """Check what one table row cannot check: the district must belong to the city of the address."""
        super().clean()
        if self.district_id and self.city_id and self.district.city_id != self.city_id:
            raise ValidationError({"district": _("District belongs to another city")})
