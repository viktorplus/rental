"""The popular lists: activity/popular-searches/ and activity/popular-listings/, open to everyone."""

from django.db.models import QuerySet
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, viewsets
from rest_framework.permissions import AllowAny

from apps.activity.constants import POPULAR_LIMIT
from apps.activity.serializers import PopularSearchSerializer
from apps.activity.services import ActivityService
from apps.common.schema import error_responses
from apps.listings.models import Listing
from apps.listings.serializers import ListingSerializer


@extend_schema_view(list=extend_schema(
    summary=_("Popular searches"),
    description=format_lazy(_("The {limit} search words of all time that most logged-in users searched, count is the "
                              "number of people, a tie by the alphabet; open to everyone."), limit=POPULAR_LIMIT),
    responses={200: PopularSearchSerializer(many=True), **error_responses(401, 404)},
))
class PopularSearchViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """activity/popular-searches/: the popular search words, GET only."""

    permission_classes = [AllowAny]
    serializer_class = PopularSearchSerializer
    service = ActivityService()

    def get_queryset(self) -> QuerySet:
        """Take the popular keywords from the service."""
        return self.service.popular_searches()


@extend_schema_view(list=extend_schema(
    summary=_("Popular listings"),
    description=format_lazy(_("The {limit} public listings with the most visits of logged-in users, then the newest; "
                              "open to everyone."), limit=POPULAR_LIMIT),
    responses={200: ListingSerializer(many=True), **error_responses(401, 404)},
))
class PopularListingViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """activity/popular-listings/: the most visited public listings, GET only."""

    permission_classes = [AllowAny]
    serializer_class = ListingSerializer
    service = ActivityService()

    def get_queryset(self) -> QuerySet[Listing]:
        """Take the most visited listings from the service."""
        return self.service.popular_listings()
