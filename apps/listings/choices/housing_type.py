"""Housing types of a listing."""

from django.db import models
from django.utils.translation import gettext_lazy as _


class HousingType(models.TextChoices):
    """Housing type: the database stores the value on the left, people see the label on the right."""

    APARTMENT = "apartment", _("Apartment")
    HOUSE = "house", _("House")
    STUDIO = "studio", _("Studio")
    ROOM = "room", _("Room")
