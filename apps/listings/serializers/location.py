from rest_framework import serializers

from apps.listings.models import City, District, Land


class LandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Land
        fields = ("id", "name")


class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = ("id", "name")


class CitySerializer(serializers.ModelSerializer):
    districts = DistrictSerializer(many=True, read_only=True)
    land_name = serializers.CharField(source="land.name", read_only=True)

    class Meta:
        model = City
        fields = ("id", "name", "land", "land_name", "districts")
