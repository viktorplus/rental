"""The AI rating of a listing in an API response."""

from rest_framework import serializers

from apps.reviews.models import ListingRating


class ListingRatingSerializer(serializers.ModelSerializer):
    """The ai_rating of the card: the score, the summary in the language of the request and when they were computed.

    Not the model or the counts: they are for the admin.
    """

    # A property of the model, not a field; null when there is no summary in the language of the request.
    summary = serializers.CharField(read_only=True, allow_null=True)

    class Meta:
        model = ListingRating
        fields = ("score", "summary", "computed_at")
        read_only_fields = fields
