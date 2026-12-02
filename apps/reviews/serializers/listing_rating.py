"""The AI rating of a listing in an API response."""

from rest_framework import serializers

from apps.reviews.models import ListingRating


class ListingRatingSerializer(serializers.ModelSerializer):
    """The ai_rating of the card: the score, the summary and when they were computed; not the model or the counts."""

    class Meta:
        model = ListingRating
        fields = ("score", "summary", "computed_at")
        read_only_fields = fields
