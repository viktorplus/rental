from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.listings.models import Address, Listing


class AddressWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        fields = ("city", "district", "street", "house_number", "apartment", "postal_code")
        # существующий адрес не ошибка; DRF 3.18 из unique_address (выражения Lower) проверку и так не строит,
        # строка страхует, если ключ перепишут на fields=[...]
        validators = []

    def validate(self, attrs):
        # правило «район из того же города» уже есть в Address.clean()
        try:
            Address(**attrs).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class ListingUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Listing
        fields = ("title", "description", "price", "rooms", "max_guests", "housing_type", "is_active")


class ListingCreateSerializer(ListingUpdateSerializer):
    address = AddressWriteSerializer()

    class Meta(ListingUpdateSerializer.Meta):
        fields = (*ListingUpdateSerializer.Meta.fields, "address")


class AddressSerializer(serializers.ModelSerializer):
    city = serializers.CharField(source="city.name")
    land = serializers.CharField(source="city.land.name")
    district = serializers.CharField(source="district.name", default=None)

    class Meta:
        model = Address
        fields = ("street", "house_number", "apartment", "postal_code", "district", "city", "land")


class ListingSerializer(serializers.ModelSerializer):
    address = AddressSerializer(read_only=True)

    class Meta:
        model = Listing
        fields = ("id", "owner", "title", "description", "price", "rooms", "max_guests", "housing_type",
                  "is_active", "address", "created_at", "updated_at")
        read_only_fields = fields
