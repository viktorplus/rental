"""Listing photo serializers: the upload input and the photo in a response."""

from django.db import models
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.listings.models import ListingPhoto


@extend_schema_field(OpenApiTypes.BINARY)
class UploadedImageField(serializers.ImageField):
    """An image in a request: the schema asks for a file (binary), not for an address (uri)."""


class ListingPhotoUploadSerializer(serializers.ModelSerializer):
    """Input of an upload: the image field; Pillow checks it is a picture, the model validators its size and format.

    The number of photos of the listing is checked by the model clean() in the service: it needs the listing.
    """

    serializer_field_mapping = {**serializers.ModelSerializer.serializer_field_mapping,
                                models.ImageField: UploadedImageField}

    class Meta:
        model = ListingPhoto
        fields = ("image",)


class ListingPhotoSerializer(serializers.ModelSerializer):
    """A photo in a response: its pk, the full address of the file and its position in the card."""

    # With the request in the context the address is absolute: http://<host>/media/listings/...
    url = serializers.ImageField(source="image", read_only=True)

    class Meta:
        model = ListingPhoto
        fields = ("id", "url", "position")
        read_only_fields = fields
