from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower

from apps.common.models import BaseModel
from apps.listings.constants import POSTAL_CODE_LENGTH, POSTAL_CODE_REGEX


class Address(BaseModel):
    street = models.CharField("улица", max_length=150)
    house_number = models.CharField("номер дома", max_length=10)
    # пусто — дом целиком
    apartment = models.CharField("квартира", max_length=20, blank=True)
    postal_code = models.CharField(
        "индекс", max_length=POSTAL_CODE_LENGTH,
        validators=[RegexValidator(POSTAL_CODE_REGEX, "Postal code must be 5 digits")],
    )
    city = models.ForeignKey("listings.City", on_delete=models.PROTECT, related_name="addresses",
                             verbose_name="город")
    district = models.ForeignKey("listings.District", on_delete=models.PROTECT, related_name="addresses",
                                 null=True, blank=True, verbose_name="район")

    class Meta:
        db_table = "addresses"
        verbose_name = "адрес"
        verbose_name_plural = "адреса"
        ordering = ["street", "house_number"]
        constraints = [
            models.UniqueConstraint("city", "postal_code", Lower("street"), Lower("house_number"), Lower("apartment"),
                                    name="unique_address", violation_error_message="Address already exists"),
        ]

    def __str__(self):
        apartment = f", apt. {self.apartment}" if self.apartment else ""
        return f"{self.street} {self.house_number}{apartment}, {self.postal_code} {self.city}"

    def clean(self):
        super().clean()
        if self.district_id and self.city_id and self.district.city_id != self.city_id:
            raise ValidationError({"district": "District belongs to another city"})
