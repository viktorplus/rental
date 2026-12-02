"""The booking addresses: bookings/ (mine and new), bookings/incoming/, bookings/{pk}/."""

from typing import Any

from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from apps.bookings.models import Booking
from apps.bookings.permissions import IsBookingParty
from apps.bookings.serializers import BookingCreateSerializer, BookingQuerySerializer, BookingSerializer
from apps.bookings.services import BookingService
from apps.users.permissions import IsLandlord, IsTenant


@extend_schema_view(
    list=extend_schema(description=_("My bookings as a tenant in pages, the latest check-in first; ?state=active "
                                     "(pending and confirmed) or completed."), parameters=[BookingQuerySerializer]),
    create=extend_schema(description=_("A new pending booking of a public listing; the night price is the listing "
                                       "price now. An unknown or not public listing 404 listing_not_found, before "
                                       "any check against it. Own listing 403 own_listing, too many pending "
                                       "requests 409 pending_limit_reached, taken dates 409 dates_unavailable."),
                         request=BookingCreateSerializer, responses={201: BookingSerializer}),
    retrieve=extend_schema(description=_("One booking for its tenant or the landlord of its listing: night price, "
                                         "nights, sum, cancellation. Anyone else 403 not_your_booking.")),
)
class BookingViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.RetrieveModelMixin,
                     viewsets.GenericViewSet):
    """bookings/: my bookings and a new one; bookings/incoming/: bookings of my listings; bookings/{pk}/: one."""

    serializer_class = BookingSerializer
    # The address takes only a UUID as pk: any other string matches no route and gets the common JSON 404.
    lookup_value_converter = "uuid"
    service = BookingService()

    def get_permissions(self) -> list[BasePermission]:
        """Pick the permissions by action; list keeps the default from the settings: logged in."""
        if self.action == "create":
            return [IsTenant()]
        if self.action == "incoming":
            return [IsLandlord()]
        if self.action == "retrieve":
            return [*super().get_permissions(), IsBookingParty()]
        return super().get_permissions()

    def get_serializer_class(self) -> type[BaseSerializer]:
        """The input serializer for create; every answer is BookingSerializer."""
        return BookingCreateSerializer if self.action == "create" else BookingSerializer

    def get_queryset(self) -> QuerySet[Booking]:
        """Take the bookings from the service: of my listings for incoming, my own otherwise; ?state= narrows."""
        query = BookingQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        state = query.validated_data.get("state")
        if self.action == "incoming":
            return self.service.list_incoming(self.request.user, state)
        return self.service.list_mine(self.request.user, state)

    def get_object(self) -> Booking:
        """Take the booking from the service (an unknown one is 404), then check that the user is its side."""
        booking = self.service.get_booking(self.kwargs[self.lookup_field])
        self.check_object_permissions(self.request, booking)
        return booking

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Check the input, create the booking through the service and return it: 201."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking = self.service.create_booking(request.user, serializer.validated_data)
        return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)

    @extend_schema(description=_("Bookings of my listings in pages, the latest check-in first; ?state= as in "
                                 "bookings/."), parameters=[BookingQuerySerializer],
                   responses=BookingSerializer(many=True))
    @action(detail=False)
    def incoming(self, request: Request) -> Response:
        """GET bookings/incoming/: the bookings of the landlord's listings in pages."""
        return self.list(request)
