from django.db import models


class HousingType(models.TextChoices):
    # слева — значение в базе и в API, справа — подпись для людей (админка, документация)
    APARTMENT = "apartment", "Квартира"
    HOUSE = "house", "Дом"
    STUDIO = "studio", "Студия"
    ROOM = "room", "Комната"