"""Booking serializers: the input of a new booking and a booking in an API response."""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.bookings.models import Booking
from apps.listings.models import Listing


class BookingCreateSerializer(serializers.ModelSerializer):
    """Input of a new booking: the listing, the dates and the number of guests."""

    # Only live (objects skips deleted ones) and active listings: an unknown, deleted or hidden listing
    # is a 400 error on the listing field, and validated_data holds the Listing object itself.
    listing = serializers.PrimaryKeyRelatedField(queryset=Listing.objects.filter(is_active=True))

    class Meta:
        model = Booking
        fields = ("listing", "start_date", "end_date", "guests")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Run the model rules on a booking built from the input; their errors go to the fields."""
        # The rules live in Booking.clean(): check-out after check-in, the night limit, check-in date, guests within
        # the listing limit. DRF does not call clean() itself. The tenant and the night price are set by the service.
        try:
            Booking(**attrs).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class BookingSerializer(serializers.ModelSerializer):
    """A booking in an API response: the night price, nights, the sum and the cancellation."""

    # An explicitly declared field is not touched by read_only_fields: read_only=True is set here.
    # listing_title reads the listing of every booking: the view needs select_related("listing").
    listing_title = serializers.CharField(source="listing.title", read_only=True)
    # nights and total_price are model properties, not columns: their types are declared here.
    nights = serializers.IntegerField(read_only=True)
    total_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Booking
        fields = ("id", "listing", "listing_title", "tenant", "start_date", "end_date", "guests", "status",
                  "price_per_night", "nights", "total_price", "cancelled_at", "cancellation_reason",
                  "created_at", "updated_at")
        read_only_fields = fields
