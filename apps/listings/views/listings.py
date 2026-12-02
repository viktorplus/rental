"""The listing addresses: the catalog for everyone and the owner's create, edit, delete and my listings."""

from typing import Any

from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from apps.common.filters import StrictOrderingFilter
from apps.listings.filters import ListingFilter
from apps.listings.models import Listing
from apps.listings.permissions import IsListingOwner
from apps.listings.serializers import ListingCreateSerializer, ListingSerializer, ListingUpdateSerializer
from apps.listings.services import ListingService
from apps.users.permissions import IsLandlord


@extend_schema_view(
    list=extend_schema(description=_("Public listings in pages: active ones of verified landlords, newest first. "
                                     "Filters, free dates (available_from with available_to), search in title and "
                                     "description, ordering by price or date; a wrong value is 400 with the "
                                     "parameter under fields.")),
    retrieve=extend_schema(description=_("One listing: a public one for everyone, and the owner's own live one even "
                                         "if hidden; a deleted, another's hidden or unknown one is 404.")),
    create=extend_schema(description=_("A new listing of the landlord: the address is found or created; a live "
                                       "listing at the address already is 409 address_taken."),
                         request=ListingCreateSerializer, responses={201: ListingSerializer}),
    partial_update=extend_schema(description=_("The owner changes the listing, is_active hides or shows it; the "
                                               "address does not change. Another landlord's listing is 403."),
                                 request=ListingUpdateSerializer, responses=ListingSerializer),
    destroy=extend_schema(description=_("The owner deletes the listing softly; only the admin can restore it. With "
                                        "bookings ahead (a waiting request, a confirmed stay that has not ended) 409 "
                                        "listing_has_bookings."), responses={204: None}),
)
class ListingViewSet(viewsets.ModelViewSet):
    """listings/: the catalog, create; listings/{pk}/: read, edit, delete; listings/my/: the owner's listings."""

    # No PUT: replacing a whole listing with its address would be a new listing. PUT gets 405 method_not_allowed.
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    # The address takes only a UUID as pk: any other string matches no route and gets the common JSON 404.
    lookup_value_converter = "uuid"
    service = ListingService()
    # The catalog list only: filters, ?search= in title and description, ?ordering= by price or date.
    # filter_queryset() is called by list(); my and get_object() do not call it.
    filter_backends = [DjangoFilterBackend, SearchFilter, StrictOrderingFilter]
    filterset_class = ListingFilter
    search_fields = ["title", "description"]
    ordering_fields = ["price", "created_at"]
    ordering = ["-created_at"]

    def get_permissions(self) -> list[BasePermission]:
        """Pick the permissions by action: reading is open, writing is for a landlord, a change for the owner."""
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        if self.action in ("create", "my"):
            return [IsLandlord()]
        # partial_update and destroy: the role first (401 without login, 403 without the role), then the object.
        return [IsLandlord(), IsListingOwner()]

    def get_serializer_class(self) -> type[BaseSerializer]:
        """Input serializers for create and edit; every answer is ListingSerializer."""
        if self.action == "create":
            return ListingCreateSerializer
        if self.action == "partial_update":
            return ListingUpdateSerializer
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

    @extend_schema(description=_("All live listings of the landlord in pages, hidden ones and those the admin has "
                                 "not verified yet too; newest first."),
                   responses=ListingSerializer(many=True), filters=False)
    @action(detail=False, url_path="my")
    def my(self, request: Request) -> Response:
        """GET listings/my/: the owner's listings in pages."""
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)
