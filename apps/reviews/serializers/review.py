"""Review serializers: the input of a new review and of an edit, a review and a rating in an API response."""

from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.reviews.constants import MAX_RATING, MIN_RATING
from apps.reviews.models import Review


class ReviewCreateSerializer(serializers.ModelSerializer):
    """Input of a new review: the booking, the rating and the comment (its limit comes from the model field)."""

    # Only the UUID: the service finds the booking (unknown 404), checks whose it is (403) and only then its state
    # (409), so a booking of somebody else tells nothing about its status. The rating and the comment are checked here
    # by the validators of the model fields.
    booking = serializers.UUIDField()

    class Meta:
        model = Review
        fields = ("booking", "rating", "comment")


class ReviewUpdateSerializer(serializers.ModelSerializer):
    """Input of a review edit: only the rating and the comment; whether the edit is allowed decides the service."""

    class Meta:
        model = Review
        fields = ("rating", "comment")


class ReviewSerializer(serializers.ModelSerializer):
    """A review in an API response: the author is the tenant's first name, without a link to the booking."""

    # An explicitly declared field is not touched by read_only_fields: read_only=True is set here.
    author = serializers.CharField(source="booking.tenant.first_name", read_only=True)
    previous_listing = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = ("id", "author", "rating", "comment", "created_at", "edited_at", "previous_listing")
        read_only_fields = fields

    def get_previous_listing(self, review: Review) -> bool:
        """Tell whether the review is about an earlier listing of the pair than the one in context["listing"]."""
        # The reviews of a listing come with those of earlier listings at the same address and of the same owner.
        listing = self.context.get("listing")
        return listing is not None and review.booking.listing_id != listing.pk


class BookingReviewSerializer(serializers.ModelSerializer):
    """The review of a booking for its author: what the form of an edit needs."""

    class Meta:
        model = Review
        fields = ("id", "rating", "comment", "edited_at")
        read_only_fields = fields


class RatingSerializer(serializers.Serializer):
    """The rating of a listing: the median of the ratings, the number of reviews per rating and their count."""

    median = serializers.FloatField(allow_null=True, read_only=True)
    distribution = serializers.DictField(child=serializers.IntegerField(), read_only=True,
                                         help_text=format_lazy(
                                             _("The number of reviews per rating, from {min} to {max}."),
                                             min=MIN_RATING, max=MAX_RATING))
    count = serializers.IntegerField(read_only=True)
