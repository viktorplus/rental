from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.bookings.constants import MAX_NIGHTS
from apps.bookings.models import Booking


class BookingCreateSerializer(serializers.ModelSerializer):
    # только id: объявление найдёт сервис броней
    listing = serializers.UUIDField()

    class Meta:
        model = Booking
        fields = ("listing", "start_date", "end_date", "guests")

    def validate(self, attrs):
        start_date, end_date = attrs["start_date"], attrs["end_date"]
        # те же правила стоят CHECK в таблице; здесь — чтобы клиент получил 400 с полем, а не IntegrityError
        if end_date <= start_date:
            raise serializers.ValidationError({"end_date": "End date must be after start date"})
        if (end_date - start_date).days > MAX_NIGHTS:
            raise serializers.ValidationError({"end_date": f"Booking cannot be longer than {MAX_NIGHTS} nights"})
        # listing_id тут нет, поэтому guests <= max_guests объявления проверит сервис броней
        try:
            Booking(start_date=start_date, end_date=end_date).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class BookingSerializer(serializers.ModelSerializer):
    # явно объявленное поле read_only_fields не касается: read_only=True ставим сами
    listing_title = serializers.CharField(source="listing.title", read_only=True)

    class Meta:
        model = Booking
        fields = ("id", "listing", "listing_title", "tenant", "start_date", "end_date", "guests", "status",
                  "total_price", "cancelled_at", "created_at", "updated_at")
        read_only_fields = fields
