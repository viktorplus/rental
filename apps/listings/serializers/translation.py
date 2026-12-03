"""Listing translation serializers: the input of the owner's text and a translation in a response."""

from rest_framework import serializers

from apps.listings.models import ListingTranslation


class ListingTranslationWriteSerializer(serializers.ModelSerializer):
    """Input of a translation: both texts, with the limits of the model fields; the language is in the address."""

    class Meta:
        model = ListingTranslation
        fields = ("title", "description")


class ListingTranslationSerializer(serializers.ModelSerializer):
    """A translation in a response to the owner; is_machine tells the text of the model from the owner's own."""

    class Meta:
        model = ListingTranslation
        fields = ("language", "title", "description", "is_machine")
        read_only_fields = fields
