"""Review serializers: the input of a new review, the input of an edit and a review in an API response."""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.bookings.models import Booking
from apps.reviews.constants import REVIEWABLE_STATUSES
from apps.reviews.models import Review


class ReviewCreateSerializer(serializers.ModelSerializer):
    """Input of a new review: the booking, the rating and the comment (its limit comes from the model field)."""

    # Only bookings in a status that can be reviewed: an unknown, pending or cancelled booking is a 400 error on
    # the booking field. Whose booking it is, is checked by the permissions; check-out and the window by clean().
    booking = serializers.PrimaryKeyRelatedField(queryset=Booking.objects.filter(status__in=REVIEWABLE_STATUSES))

    class Meta:
        model = Review
        fields = ("booking", "rating", "comment")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Run the model rules on a review built from the input: the stay is over and the window is open."""
        try:
            Review(**attrs).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class ReviewUpdateSerializer(serializers.ModelSerializer):
    """Input of a review edit: only the rating and the comment; whether the edit is allowed decides the service."""

    class Meta:
        model = Review
        fields = ("rating", "comment")


class ReviewSerializer(serializers.ModelSerializer):
    """A review in an API response: the author is the tenant's first name, without a link to the booking."""

    # An explicitly declared field is not touched by read_only_fields: read_only=True is set here.
    author = serializers.CharField(source="booking.tenant.first_name", read_only=True)

    class Meta:
        model = Review
        fields = ("id", "author", "rating", "comment", "created_at")
        read_only_fields = fields
