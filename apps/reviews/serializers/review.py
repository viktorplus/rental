from rest_framework import serializers

from apps.reviews.models import Review


class ReviewCreateSerializer(serializers.ModelSerializer):
    # только id: бронь найдёт сервис отзывов
    booking = serializers.UUIDField()

    class Meta:
        model = Review
        fields = ("booking", "rating", "comment")


class ReviewSerializer(serializers.ModelSerializer):
    # явно объявленное поле read_only_fields не касается: read_only=True ставим сами
    author = serializers.CharField(source="booking.tenant.first_name", read_only=True)

    class Meta:
        model = Review
        fields = ("id", "author", "rating", "comment", "created_at")
        read_only_fields = fields
