"""Place dictionary serializers: land, city and district."""

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.listings.models import City, District, Land


class LandSerializer(serializers.ModelSerializer):
    """A land in an API response."""

    class Meta:
        model = Land
        fields = ("id", "name")
        # The place dictionaries are only read through the API.
        read_only_fields = fields


class DistrictSerializer(serializers.ModelSerializer):
    """A district in an API response."""

    class Meta:
        model = District
        fields = ("id", "name")
        read_only_fields = fields


class CitySerializer(serializers.ModelSerializer):
    """A city in an API response: with the name of its land and its districts."""

    districts = DistrictSerializer(many=True, read_only=True)
    land_name = serializers.CharField(source="land.name", read_only=True)

    class Meta:
        model = City
        fields = ("id", "name", "land", "land_name", "districts")
        read_only_fields = fields


class CityQuerySerializer(serializers.Serializer):
    """The query string of the city list: ?land=<uuid>; a value that is not a UUID is a 400 field error."""

    land = serializers.UUIDField(required=False, help_text=_("The id of a land: only its cities."))
