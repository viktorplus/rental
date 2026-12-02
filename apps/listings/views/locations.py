"""The place dictionary addresses: locations/lands/ and locations/cities/."""

from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, viewsets
from rest_framework.permissions import AllowAny

from apps.common.schema import error_responses
from apps.listings.models import City, Land
from apps.listings.serializers import CityQuerySerializer, CitySerializer, LandSerializer
from apps.listings.services import LocationService


# description is the text for API clients in Swagger; the docstring stays for developers.
@extend_schema_view(list=extend_schema(summary=_("List lands"), description=_("All lands, one list without pages."),
                                       responses={200: LandSerializer(many=True), **error_responses(401)}))
class LandViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """GET locations/lands/: all lands, one list without pages."""

    permission_classes = [AllowAny]
    serializer_class = LandSerializer
    # A dictionary of a few rows: the client needs it whole, for a drop-down list.
    pagination_class = None
    service = LocationService()

    def get_queryset(self) -> QuerySet[Land]:
        """Take the lands from the service."""
        return self.service.list_lands()


# parameters puts ?land= into the schema: the view reads it itself, so drf-spectacular cannot see it.
@extend_schema_view(list=extend_schema(
    summary=_("List cities"),
    description=_("Cities with their land and districts, one list without pages; ?land= leaves one land."),
    parameters=[CityQuerySerializer],
    responses={200: CitySerializer(many=True), **error_responses(400, 401)},
))
class CityViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """GET locations/cities/?land=<uuid>: the cities of a land with their districts, one list without pages."""

    permission_classes = [AllowAny]
    serializer_class = CitySerializer
    pagination_class = None
    service = LocationService()

    def get_queryset(self) -> QuerySet[City]:
        """Check the query string and take the cities of the land from the service."""
        # A land that is not a UUID: ValidationError, the common handler answers 400 with fields.land.
        query = CityQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        return self.service.list_cities(query.validated_data.get("land"))
