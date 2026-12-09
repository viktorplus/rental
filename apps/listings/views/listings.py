"""The listing addresses: the catalog for everyone and the owner's create, edit, delete and my listings."""

from typing import Any
from uuid import UUID

from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from apps.activity.services import ActivityService
from apps.common.filters import StrictOrderingFilter
from apps.common.schema import error_responses
from apps.listings.filters import ListingFilter, ListingSearchFilter
from apps.listings.models import Listing, validate_photo_request_size
from apps.listings.permissions import IsListingOwner
from apps.listings.serializers import (
    ListingCreateSerializer,
    ListingDetailSerializer,
    ListingPhotoSerializer,
    ListingPhotoUploadSerializer,
    ListingSerializer,
    ListingTranslationSerializer,
    ListingTranslationWriteSerializer,
    ListingUpdateSerializer,
)
from apps.listings.services import ListingPhotoService, ListingService, ListingTranslationService
from apps.reviews.serializers import ReviewSerializer
from apps.reviews.services import AiRatingService, ReviewService
from apps.users.permissions import IsLandlord


@extend_schema_view(
    list=extend_schema(summary=_("Search listings"),
                       description=_("Public listings in pages: active ones of verified landlords, newest first. "
                                     "Filters, free dates (available_from with available_to), search in title and "
                                     "description, ordering by price, date, reviews_count or views_count; a wrong "
                                     "value is 400 with the parameter under fields. The search of a logged-in user "
                                     "on the first page is recorded for the popular searches."),
                       parameters=[OpenApiParameter("search", str, description=_(
                           "Words to look for in the title and the description, in any language and letter case."))],
                       responses={200: ListingSerializer(many=True), **error_responses(400, 401, 404)}),
    retrieve=extend_schema(summary=_("Show a listing"),
                           description=_("One listing with its rating by the full address and the owner: median, "
                                         "number of reviews per rating, count. A public one for everyone, and the "
                                         "owner's own live one even if hidden; a deleted, another's hidden or "
                                         "unknown one is 404. A visit of a logged-in user who is not the owner is "
                                         "recorded."),
                           responses={200: ListingDetailSerializer, **error_responses(401, 404)}),
    create=extend_schema(summary=_("Create a listing"),
                         description=_("A new listing of the landlord: the address is found or created; a live "
                                       "listing at the address already is 409 address_taken."),
                         request=ListingCreateSerializer,
                         responses={201: ListingSerializer, **error_responses(400, 401, 403, 409)}),
    partial_update=extend_schema(summary=_("Change a listing"),
                                 description=_("The owner changes the listing, is_active hides or shows it; hiding "
                                               "rejects the requests that wait for an answer, their tenants get a "
                                               "mail. The address does not change. Another landlord's listing is "
                                               "403."),
                                 request=ListingUpdateSerializer,
                                 responses={200: ListingSerializer, **error_responses(400, 401, 403, 404)}),
    destroy=extend_schema(summary=_("Delete a listing"),
                          description=_("The owner deletes the listing softly; only the admin can restore it. With "
                                        "bookings ahead (a waiting request, a confirmed stay that has not ended) 409 "
                                        "listing_has_bookings."),
                          responses={204: None, **error_responses(401, 403, 404, 409)}),
)
class ListingViewSet(viewsets.ModelViewSet):
    """listings/: the catalog, create; listings/{pk}/: read, edit, delete; listings/my/: the owner's listings.

    listings/{pk}/reviews/: the reviews of the listing and of earlier listings at its address by the same owner.
    listings/{pk}/photos/ and listings/{pk}/photos/{photo_pk}/: the owner adds and deletes photos.
    listings/{pk}/translations/ and listings/{pk}/translations/{language}/: the owner reads and writes translations.
    """

    # No PUT: replacing a whole listing with its address would be a new listing. PUT gets 405 method_not_allowed.
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    # The address takes only a UUID as pk: any other string matches no route and gets the common JSON 404.
    lookup_value_converter = "uuid"
    service = ListingService()
    photo_service = ListingPhotoService()
    translation_service = ListingTranslationService()
    review_service = ReviewService()
    ai_rating_service = AiRatingService()
    activity_service = ActivityService()
    # The catalog list only: filters, ?search= in the title and description of any language, ?ordering= by price, date
    # and the counts.
    # filter_queryset() is called by list(); my and get_object() do not call it.
    filter_backends = [DjangoFilterBackend, ListingSearchFilter, StrictOrderingFilter]
    filterset_class = ListingFilter
    ordering_fields = ["price", "created_at", "reviews_count", "views_count"]
    ordering = ["-created_at"]

    def get_permissions(self) -> list[BasePermission]:
        """Pick the permissions by action: reading is open, writing is for a landlord, a change for the owner."""
        if self.action in ("list", "retrieve", "reviews"):
            return [AllowAny()]
        if self.action in ("create", "my"):
            return [IsLandlord()]
        # partial_update, destroy, the photos and the translations: the role first (401 without login, 403 without the
        # role), then the object.
        return [IsLandlord(), IsListingOwner()]

    def get_serializer_class(self) -> type[BaseSerializer]:
        """Input serializers for create and edit; the card is ListingDetailSerializer, the rest ListingSerializer."""
        if self.action == "create":
            return ListingCreateSerializer
        if self.action == "partial_update":
            return ListingUpdateSerializer
        if self.action == "retrieve":
            return ListingDetailSerializer
        return ListingSerializer

    def get_queryset(self) -> QuerySet[Listing]:
        """Take the listings from the service: the owner's own for my, the public ones otherwise."""
        if self.action == "my":
            return self.service.my_listings(self.request.user)
        return self.service.list_listings()

    def get_object(self) -> Listing:
        """Take a listing this user may see from the service (otherwise 404), then check the object permissions."""
        listing = self.service.get_listing(self.kwargs[self.lookup_field], self.request.user)
        self.check_object_permissions(self.request, listing)
        return listing

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Return the catalog page, then record the search: only after a successful answer."""
        response = super().list(request, *args, **kwargs)
        self.activity_service.record_search(request.user, request.query_params.get("search", ""),
                                            self.paginator.page.number)
        return response

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Return the listing card with the rating of its pair "full address + owner"; record the visit."""
        listing = self.get_object()
        listing.rating = self.review_service.rating_summary(listing)
        listing.ai_rating = self.ai_rating_service.rating_of(listing)
        self.activity_service.record_visit(request.user, listing)
        return Response(ListingDetailSerializer(listing, context=self.get_serializer_context()).data)

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Check the input, create the listing through the service and return it: 201."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        listing = self.service.create_listing(request.user, serializer.validated_data)
        # The context carries the request: is_mine of the response compares the owner with request.user.
        return Response(ListingSerializer(listing, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Check the changed fields, save them through the service and return the listing."""
        listing = self.get_object()
        serializer = self.get_serializer(listing, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        listing = self.service.update_listing(listing, serializer.validated_data)
        return Response(ListingSerializer(listing, context=self.get_serializer_context()).data)

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Delete the listing softly through the service: 204 without a body."""
        self.service.delete_listing(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(summary=_("My listings"),
                   description=_("All live listings of the landlord in pages, hidden ones and those the admin has "
                                 "not verified yet too; newest first."),
                   responses={200: ListingSerializer(many=True), **error_responses(401, 403, 404)}, filters=False)
    @action(detail=False, url_path="my")
    def my(self, request: Request) -> Response:
        """GET listings/my/: the owner's listings in pages."""
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    @extend_schema(summary=_("Add a photo"),
                   description=_("The owner sends a picture as multipart/form-data in the image field; it goes after "
                                 "the last photo of the listing. Not a picture, a format that is not taken, a file "
                                 "over the size limit or a listing that has the most photos already is 400, the text "
                                 "under fields.image names the rule. Another landlord's listing is 403 before the "
                                 "file is checked."),
                   request={"multipart/form-data": ListingPhotoUploadSerializer},
                   responses={201: ListingPhotoSerializer, **error_responses(400, 401, 403, 404)})
    @action(detail=True, methods=["post"], url_path="photos", url_name="photo-list", parser_classes=[MultiPartParser])
    def photos(self, request: Request, pk: str | None = None) -> Response:
        """POST listings/{pk}/photos/: the listing and its owner first (404, 403), then the file (400)."""
        listing = self.get_object()
        # Before request.data: DRF reads and parses the multipart body only when request.data is touched.
        size = request.META.get("CONTENT_LENGTH", "")
        validate_photo_request_size(int(size) if size.isdigit() else 0)
        serializer = ListingPhotoUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        photo = self.photo_service.add_photo(listing, serializer.validated_data["image"])
        return Response(ListingPhotoSerializer(photo, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)

    @extend_schema(summary=_("Delete a photo"),
                   description=_("The owner deletes a photo of the listing together with its file. A photo the "
                                 "listing does not have is 404 photo_not_found."),
                   responses={204: None, **error_responses(401, 403, 404)})
    @action(detail=True, methods=["delete"], url_path="photos/<uuid:photo_pk>", url_name="photo-detail")
    def photo(self, request: Request, pk: str | None = None, photo_pk: UUID | None = None) -> Response:
        """DELETE listings/{pk}/photos/{photo_pk}/: 204 without a body."""
        self.photo_service.delete_photo(self.get_object(), photo_pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(summary=_("Translations of a listing"),
                   description=_("The owner reads the translations of the listing, one list without pages; is_machine "
                                 "marks a text written by a language model. The original text is in the listing."),
                   responses={200: ListingTranslationSerializer(many=True), **error_responses(401, 403, 404)},
                   filters=False)
    @action(detail=True, url_path="translations", url_name="translation-list", pagination_class=None)
    def translations(self, request: Request, pk: str | None = None) -> Response:
        """GET listings/{pk}/translations/: the translations of the owner's listing."""
        translations = self.translation_service.list_translations(self.get_object())
        return Response(ListingTranslationSerializer(translations, many=True).data)

    @extend_schema(summary=_("Write a translation"),
                   description=_("The owner writes the text of the listing in this language: 201 for the first one, "
                                 "200 over a text that is there. The language model does not change it any more. The "
                                 "original or an unknown language is 400 under fields.language."),
                   request=ListingTranslationWriteSerializer,
                   responses={200: ListingTranslationSerializer, 201: ListingTranslationSerializer,
                              **error_responses(400, 401, 403, 404)})
    # PUT only here: the addresses of the listing itself do not take it.
    @action(detail=True, methods=["put"], url_path="translations/<str:language>", url_name="translation-detail",
            http_method_names=["put", "delete", "options"])
    def translation(self, request: Request, pk: str | None = None, language: str = "") -> Response:
        """PUT listings/{pk}/translations/{language}/: the listing and its owner first (404, 403), then the text."""
        listing = self.get_object()
        serializer = ListingTranslationWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        translation, created = self.translation_service.set_translation(listing, language, **serializer.validated_data)
        return Response(ListingTranslationSerializer(translation).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @extend_schema(summary=_("Delete a translation"),
                   description=_("The owner deletes the translation: the listing shows its original text in this "
                                 "language until the language model translates it again. A language without a "
                                 "translation is 404 translation_not_found."),
                   responses={204: None, **error_responses(401, 403, 404)})
    @translation.mapping.delete
    def delete_translation(self, request: Request, pk: str | None = None, language: str = "") -> Response:
        """DELETE listings/{pk}/translations/{language}/: 204 without a body."""
        self.translation_service.delete_translation(self.get_object(), language)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(summary=_("Reviews of a listing"),
                   description=_("Reviews of the listing in pages, newest first, open to everyone: those of earlier "
                                 "listings of the same full address and owner too, marked previous_listing: true. "
                                 "A listing the user may not see is 404."),
                   responses={200: ReviewSerializer(many=True), **error_responses(401, 404)}, filters=False)
    @action(detail=True)
    def reviews(self, request: Request, pk: str | None = None) -> Response:
        """GET listings/{pk}/reviews/: the reviews of the pair "full address + owner" of the listing in pages."""
        listing = self.get_object()
        page = self.paginate_queryset(self.review_service.listing_reviews(listing))
        return self.get_paginated_response(ReviewSerializer(page, many=True, context={"listing": listing}).data)
