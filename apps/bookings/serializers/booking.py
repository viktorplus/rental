"""Booking serializers: the input of a new booking and a booking in an API response."""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from drf_spectacular.extensions import OpenApiSerializerExtension
from drf_spectacular.openapi import AutoSchema
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.bookings.choices import BookingState
from apps.bookings.constants import TENANT_NAME_STATUSES
from apps.bookings.models import Booking, cancellation_error
from apps.reviews.models import new_review_error
from apps.reviews.permissions import CanReview
from apps.reviews.serializers import BookingReviewSerializer

# The fields only the tenant of the booking gets.
TENANT_FIELDS = ("review", "can_review")


class BookingCreateSerializer(serializers.ModelSerializer):
    """Input of a new booking: the listing, the dates and the number of guests."""

    # A UUID, not PrimaryKeyRelatedField: the booking service finds the listing itself by the one rule of a public
    # listing, as the catalog does, and locks its row. An unknown, deleted, hidden or not yet public listing gets
    # 404 listing_not_found, as in the catalog. PrimaryKeyRelatedField would look the listing up a second time,
    # without the lock, and would answer 400.
    listing = serializers.UUIDField()

    class Meta:
        model = Booking
        fields = ("listing", "start_date", "end_date", "guests")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Run the model rules that need no listing on a booking built from the input; their errors go to the fields."""
        # The rules live in Booking.clean(): check-out after check-in, the night limit, the check-in date. DRF does not
        # call clean() itself. The rules of the listing (guests within its limit, not one's own listing), the tenant
        # and the night price are the service's: it finds the listing first.
        fields = {name: value for name, value in attrs.items() if name != "listing"}
        try:
            Booking(**fields).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class BookingSerializer(serializers.ModelSerializer):
    """A booking in an API response: the night price, nights, the sum, the cancellation and the tenant's name."""

    # An explicitly declared field is not touched by read_only_fields: read_only=True is set here.
    # listing_title reads the listing of every booking and its translations: the repository loads both.
    listing_title = serializers.CharField(source="listing.localized.title", read_only=True)
    # nights and total_price are model properties, not columns: their types are declared here.
    nights = serializers.IntegerField(read_only=True)
    total_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    # The landlord meets the guest at check-in, so the name is shown once the booking is confirmed; it reads the tenant
    # of the booking: the view needs select_related("tenant").
    tenant_name = serializers.SerializerMethodField()
    # Only for the tenant (TENANT_FIELDS): the review to edit, and whether to offer a new one.
    review = serializers.SerializerMethodField(help_text=_(
        "Only in the answers to the tenant of the booking: the live review of the stay, or null."))
    can_review = serializers.SerializerMethodField(help_text=_(
        "Only in the answers to the tenant of the booking: whether POST reviews/ accepts a new review of it now."))
    can_cancel = serializers.SerializerMethodField(help_text=_(
        "Whether POST bookings/{pk}/cancel/ accepts a cancellation by you now; a landlord also gives a reason."))

    class Meta:
        model = Booking
        fields = ("id", "listing", "listing_title", "tenant_name", "start_date", "end_date", "guests", "status",
                  "price_per_night", "nights", "total_price", "cancelled_at", "cancellation_reason",
                  "review", "can_review", "can_cancel", "created_at", "updated_at")
        read_only_fields = fields

    def get_tenant_name(self, booking: Booking) -> str | None:
        """The tenant's first and last name for a confirmed or completed booking, otherwise null."""
        if booking.status not in TENANT_NAME_STATUSES:
            return None
        return booking.tenant.get_full_name()

    @extend_schema_field(BookingReviewSerializer(allow_null=True))
    def get_review(self, booking: Booking) -> dict[str, Any] | None:
        """The live review of the stay, or null."""
        review = next((review for review in booking.all_reviews if not review.is_deleted), None)
        return BookingReviewSerializer(review).data if review else None

    def get_can_review(self, booking: Booking) -> bool:
        """Tell whether reviews/ accepts a new review now: by the rule of a new review and the permission to write."""
        request = self.context.get("request")
        return (request is not None and new_review_error(booking, booking.all_reviews) is None
                and CanReview().has_permission(request, None))

    def get_can_cancel(self, booking: Booking) -> bool:
        """Tell whether the user may cancel the booking today: by cancellation_error(), the rule of the service."""
        request = self.context.get("request")
        return request is not None and cancellation_error(booking, request.user, timezone.localdate()) is None

    def to_representation(self, booking: Booking) -> dict[str, Any]:
        """Leave TENANT_FIELDS out for everyone but the tenant of the booking."""
        data = super().to_representation(booking)
        request = self.context.get("request")
        if request is None or request.user.pk != booking.tenant_id:
            return {name: value for name, value in data.items() if name not in TENANT_FIELDS}
        return data


class BookingSchema(OpenApiSerializerExtension):
    """The booking in the API schema: drf-spectacular finds this class by itself."""

    target_class = BookingSerializer

    def map_serializer(self, auto_schema: AutoSchema, direction: str) -> dict[str, Any]:
        """Take TENANT_FIELDS off the required fields: the landlord of the listing does not get them."""
        schema = auto_schema._map_serializer(self.target, direction, bypass_extensions=True)
        return {**schema, "required": [name for name in schema["required"] if name not in TENANT_FIELDS]}


class BookingQuerySerializer(serializers.Serializer):
    """Query parameters of the booking lists: ?state= narrows them to active or completed bookings."""

    state = serializers.ChoiceField(choices=BookingState.choices, required=False,
                                    help_text=_("active: pending and confirmed; completed: completed."))


class IncomingBookingQuerySerializer(BookingQuerySerializer):
    """Query parameters of bookings/incoming/: ?listing= leaves the bookings of one listing."""

    listing = serializers.UUIDField(required=False, help_text=_("The id of one of my listings: only its bookings."))


class BookingCancelSerializer(serializers.Serializer):
    """Input of a cancellation: the reason, a landlord must give one; whether it is required decides the service."""

    reason = serializers.CharField(required=False, allow_blank=True,
                                   max_length=Booking._meta.get_field("cancellation_reason").max_length,
                                   help_text=_("Why the booking is cancelled; required when the landlord cancels."))
