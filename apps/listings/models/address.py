from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower

from apps.common.models import BaseModel
from apps.listings.constants import POSTAL_CODE_LENGTH, POSTAL_CODE_REGEX


class Address(BaseModel):
    """Адрес дома. Земля здесь не хранится: она есть у города (address.city.land) — 3НФ.
    По одному адресу — одно неудалённое объявление (ограничение — в модели объявления);
    комнаты одного дома сдаются как разные адреса: «13а», «13б» в номере дома."""

    street = models.CharField("улица", max_length=150)
    house_number = models.CharField("номер дома", max_length=10)  # строка: «12a», «7-9»
    postal_code = models.CharField(
        "индекс", max_length=POSTAL_CODE_LENGTH,
        validators=[RegexValidator(POSTAL_CODE_REGEX, "Postal code must be 5 digits")],
    )
    city = models.ForeignKey("listings.City", on_delete=models.PROTECT, related_name="addresses",
                             verbose_name="город")
    # район необязателен: не у каждого города в справочнике есть районы
    district = models.ForeignKey("listings.District", on_delete=models.PROTECT, related_name="addresses",
                                 null=True, blank=True, verbose_name="район")

    class Meta:
        db_table = "addresses"
        verbose_name = "адрес"
        verbose_name_plural = "адреса"
        ordering = ["street", "house_number"]
        constraints = [
            # Улица и дом — без учёта регистра: «Torstraße 5a» и «torstraße 5A» — один адрес.
            # Без fields= сообщение по умолчанию безлико («Constraint … is violated»), поэтому своё.
            models.UniqueConstraint("city", "postal_code", Lower("street"), Lower("house_number"),
                                    name="unique_address", violation_error_message="Address already exists"),
        ]

    def __str__(self):
        return f"{self.street} {self.house_number}, {self.postal_code} {self.city}"

    def clean(self):
        # «район из того же города» не выразить ограничением в базе (нужна связь через другую
        # таблицу), поэтому проверка на уровне модели: её вызывают full_clean(), админка и формы
        if self.district_id and self.city_id and self.district.city_id != self.city_id:
            raise ValidationError({"district": "District belongs to another city"})