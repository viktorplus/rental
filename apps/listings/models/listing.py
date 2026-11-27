from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Case, F, Q, Value, When

from apps.common.models import BaseModel, OrderedModel, SoftDeleteModel
from apps.listings.choices import HousingType
from apps.listings.constants import DEFAULT_MAX_GUESTS, MAX_GUESTS, MAX_ROOMS, MIN_GUESTS, MIN_PRICE, MIN_ROOMS


class Listing(BaseModel, SoftDeleteModel, OrderedModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="listings",
                              verbose_name="владелец")
    address = models.ForeignKey("listings.Address", on_delete=models.PROTECT, related_name="listings",
                                verbose_name="адрес")
    title = models.CharField("заголовок", max_length=200)
    description = models.TextField("описание")
    price = models.DecimalField("цена за ночь, EUR", max_digits=8, decimal_places=2,
                                validators=[MinValueValidator(MIN_PRICE)])
    rooms = models.PositiveSmallIntegerField("комнат",
                                             validators=[MinValueValidator(MIN_ROOMS), MaxValueValidator(MAX_ROOMS)])
    max_guests = models.PositiveSmallIntegerField("макс. гостей", default=DEFAULT_MAX_GUESTS,
                                                  validators=[MinValueValidator(MIN_GUESTS),
                                                              MaxValueValidator(MAX_GUESTS)])
    housing_type = models.CharField("тип жилья", max_length=20, choices=HousingType)
    is_active = models.BooleanField("активно", default=True)

    class Meta:
        db_table = "listings"
        verbose_name = "объявление"
        verbose_name_plural = "объявления"
        ordering = ["sort_order", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(price__gt=0), name="listing_price_positive"),
            models.CheckConstraint(condition=Q(rooms__gte=MIN_ROOMS, rooms__lte=MAX_ROOMS),
                                   name="listing_rooms_range"),
            models.CheckConstraint(condition=Q(max_guests__gte=MIN_GUESTS, max_guests__lte=MAX_GUESTS),
                                   name="listing_max_guests_range"),
            models.CheckConstraint(condition=Q(housing_type__in=HousingType.values),
                                   name="listing_housing_type_valid"),
            models.UniqueConstraint(F("address"), Case(When(deleted_at__isnull=True, then=Value(1))),
                                    name="unique_live_listing_address",
                                    violation_error_message="A live listing at this address already exists"),
        ]
        indexes = [
            models.Index(fields=["price", "rooms"], name="listing_price_rooms_idx"),
            models.Index(fields=["housing_type", "price"], name="listing_type_price_idx"),
            models.Index(fields=["-created_at"], name="listing_created_idx"),
        ]

    def __str__(self):
        return self.title
