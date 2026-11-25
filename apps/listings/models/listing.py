from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Case, F, Q, Value, When

from apps.common.models import BaseModel, OrderedModel, SoftDeleteModel
from apps.listings.choices import HousingType
from apps.listings.constants import MAX_ROOMS, MIN_PRICE, MIN_ROOMS


class Listing(BaseModel, SoftDeleteModel, OrderedModel):
    """Объявление о сдаче жилья. По одному адресу — одно неудалённое объявление (адрес 1:1).
    Удаляется мягко: брони и отзывы по нему остаются в истории, а адрес освобождается — объявление
    по нему можно создать заново."""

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
    housing_type = models.CharField("тип жилья", max_length=20, choices=HousingType)
    # снятое с показа владельцем (не удалённое): в поиске его нет, в «моих объявлениях» — есть
    is_active = models.BooleanField("активно", default=True)

    class Meta:
        db_table = "listings"
        verbose_name = "объявление"
        verbose_name_plural = "объявления"
        ordering = ["sort_order", "-created_at"]
        constraints = [
            # CHECK — правило в самой таблице: неверную строку не вставит ни API, ни админка, ни seed, ни shell
            models.CheckConstraint(condition=Q(price__gt=0), name="listing_price_positive"),
            models.CheckConstraint(condition=Q(rooms__gte=MIN_ROOMS, rooms__lte=MAX_ROOMS),
                                   name="listing_rooms_range"),
            # choices проверяются только формами и full_clean(); в базе — этим CHECK
            models.CheckConstraint(condition=Q(housing_type__in=HousingType.values),
                                   name="listing_housing_type_valid"),
            # По одному адресу — одно живое объявление (любого владельца). Удалённые (deleted_at не
            # пустой) не мешают создать объявление по этому адресу заново. Обычный вариант —
            # UniqueConstraint(fields=["address"], condition=Q(deleted_at__isnull=True)) — MySQL не умеет:
            # check --database default выдаёт models.W036, ограничение не создаётся. Поэтому вторая
            # часть ключа — выражение: 1 у живой записи, NULL у удалённой, а NULL в уникальном
            # индексе с другими NULL не конфликтует. Работает и в MySQL 8, и в SQLite.
            # Ключ — выражения, а не fields=, поэтому сообщение по умолчанию безлико — задаём своё.
            models.UniqueConstraint(F("address"), Case(When(deleted_at__isnull=True, then=Value(1))),
                                    name="unique_live_listing_address",
                                    violation_error_message="A live listing at this address already exists"),
        ]
        # Индексы — под фильтры и сортировку поиска (шаг 16). Отдельно на is_active и housing_type
        # индекс не ставим: два-четыре значения на всю таблицу, базе проще прочитать всё подряд.
        # owner и address индексы уже имеют: Django ставит индекс на каждый ForeignKey.
        indexes = [
            # price_min/price_max (+ rooms_min/rooms_max) и ordering=price
            models.Index(fields=["price", "rooms"], name="listing_price_rooms_idx"),
            # housing_type=house&price_max=100: равенство по первому столбцу, диапазон по второму
            models.Index(fields=["housing_type", "price"], name="listing_type_price_idx"),
            # сортировка, которую выбирает пользователь: ordering=-created_at («сначала новые»).
            # Порядок по умолчанию (Meta.ordering) начинается с sort_order — его этот индекс не обслуживает
            models.Index(fields=["-created_at"], name="listing_created_idx"),
        ]

    def __str__(self):
        return self.title