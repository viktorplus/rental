"""The catalog addresses: listings/ and listings/{pk}/ for reading."""

from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets
from rest_framework.permissions import AllowAny

from apps.listings.models import Listing
from apps.listings.serializers import ListingSerializer
from apps.listings.services import ListingService


@extend_schema_view(
    list=extend_schema(description=_("Public listings in pages: active ones of verified landlords, newest first.")),
    retrieve=extend_schema(description=_("One public listing; a hidden, deleted or unknown one is 404.")),
)
class ListingViewSet(viewsets.ReadOnlyModelViewSet):
    """GET listings/: public listings in pages; GET listings/{pk}/: one public listing."""

    # The catalog is open without login.
    permission_classes = [AllowAny]
    serializer_class = ListingSerializer
    # The address takes only a UUID as pk: any other string matches no route and gets the common JSON 404.
    lookup_value_converter = "uuid"
    service = ListingService()

    def get_queryset(self) -> QuerySet[Listing]:
        """Take the public listings from the service; the page class from the settings cuts them into pages."""
        return self.service.list_listings()

    def get_object(self) -> Listing:
        """Take one public listing from the service: an invisible or unknown one is 404 listing_not_found."""
        listing = self.service.get_listing(self.kwargs[self.lookup_field])
        # Object permissions are not set yet, but the call stays: they are added here later.
        self.check_object_permissions(self.request, listing)
        return listing
