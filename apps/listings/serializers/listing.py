"""Address and listing serializers: separate classes for writing and for reading."""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.listings.models import Address, Listing
from apps.listings.serializers.photo import ListingPhotoSerializer
from apps.reviews.serializers import ListingRatingSerializer, RatingSerializer


class AddressWriteSerializer(serializers.ModelSerializer):
    """An address in the listing input: the format of the fields and the district rule of the model."""

    # An address that already exists is not an error: the listing service finds it or creates a new one.
    class Meta:
        model = Address
        fields = ("city", "district", "street", "house_number", "apartment", "postal_code")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Run the model rule: the district must belong to the city of the address."""
        try:
            Address(**attrs).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class FormBooleanField(serializers.BooleanField):
    """A boolean that a form may leave out, as JSON may; DRF takes a missing one for an unticked box, False."""

    default_empty_html = serializers.empty


class ListingUpdateSerializer(serializers.ModelSerializer):
    """Input of a listing edit: everything but the address; the description limit comes from the model field."""

    serializer_field_mapping = {**serializers.ModelSerializer.serializer_field_mapping,
                                models.BooleanField: FormBooleanField}

    class Meta:
        model = Listing
        fields = ("title", "description", "price", "rooms", "max_guests", "housing_type", "is_active")


class ListingCreateSerializer(ListingUpdateSerializer):
    """Input of a new listing: the same fields and a nested address."""

    address = AddressWriteSerializer()

    class Meta(ListingUpdateSerializer.Meta):
        fields = (*ListingUpdateSerializer.Meta.fields, "address")


class AddressSerializer(serializers.ModelSerializer):
    """An address in an API response: the city, land and district as names."""

    # Explicitly declared fields are not touched by read_only_fields: read_only=True is set here.
    city = serializers.CharField(source="city.name", read_only=True)
    land = serializers.CharField(source="city.land.name", read_only=True)
    district = serializers.CharField(source="district.name", default=None, read_only=True)

    class Meta:
        model = Address
        # latitude and longitude are only output: the geocoder sets them, AddressWriteSerializer has no such fields.
        fields = ("street", "house_number", "apartment", "postal_code", "district", "city", "land", "latitude",
                  "longitude")
        read_only_fields = fields
        # The texts of the two fields in the schema (Swagger, ReDoc).
        extra_kwargs = {
            "latitude": {"help_text": _("Degrees north from Nominatim (OpenStreetMap); null until the address is "
                                        "found.")},
            "longitude": {"help_text": _("Degrees east from Nominatim (OpenStreetMap); null until the address is "
                                         "found.")},
        }


class ListingSerializer(serializers.ModelSerializer):
    """A listing in an API response; is_mine tells the caller whether the listing is theirs."""

    address = AddressSerializer(read_only=True)
    # In the language of the request: a translation, or the original text where there is none.
    title = serializers.CharField(source="localized.title", read_only=True)
    description = serializers.CharField(source="localized.description", read_only=True)
    is_mine = serializers.SerializerMethodField()
    # An annotation of the repository: the live reviews of the pair "full address + owner". A listing that was just
    # created has no annotation, and the default 0 is taken.
    reviews_count = serializers.IntegerField(read_only=True, default=0)
    # An annotation of the repository as well: the visits of the listing by logged-in users who are not its owner.
    views_count = serializers.IntegerField(read_only=True, default=0)
    # Everyone who sees the catalog sees the first photo of each listing; the other photos are in the card.
    cover = serializers.SerializerMethodField(help_text=_("Address of the first photo; null when there are no photos."))

    class Meta:
        model = Listing
        fields = ("id", "is_mine", "title", "description", "price", "rooms", "max_guests", "housing_type",
                  "is_active", "address", "cover", "reviews_count", "views_count", "created_at", "updated_at")
        read_only_fields = fields

    def get_is_mine(self, listing: Listing) -> bool:
        """True for the owner of the listing; false for anyone else, a guest and a response without a request."""
        request = self.context.get("request")
        return request is not None and listing.is_owned_by(request.user.pk)

    def get_cover(self, listing: Listing) -> str | None:
        """Return the address of the photo with the smallest position, as the card gives it, or None."""
        # all() and not first(): the repository has loaded the photos of the whole page, first() would query again.
        photos = listing.photos.all()
        return ListingPhotoSerializer(photos[0], context=self.context).data["url"] if photos else None


class ListingDetailSerializer(ListingSerializer):
    """The listing card: a listing with its rating by the pair "full address + owner" and its photos."""

    # The view puts the rating summary of the review service into the listing before the answer.
    rating = RatingSerializer(read_only=True)
    # Everyone who opens the card sees the photos of the housing, in the order of position.
    photos = ListingPhotoSerializer(many=True, read_only=True)
    # Whoever opens the card learns that the text was translated by a machine. The default is for the original text: a
    # listing has no is_machine.
    is_machine_translated = serializers.BooleanField(
        source="localized.is_machine", default=False, read_only=True,
        help_text=_("True when the title and the description are a translation written by a language model."))

    # Whoever opens the card sees the AI score next to the stars; null until rate_listings rates the pair.
    ai_rating = ListingRatingSerializer(
        read_only=True, allow_null=True,
        help_text=_("Score of the reviews by a language model, the summary in the language of the request; null until "
                    "there is a score."))

    class Meta(ListingSerializer.Meta):
        fields = (*ListingSerializer.Meta.fields, "is_machine_translated", "rating", "photos", "ai_rating")
        read_only_fields = fields
