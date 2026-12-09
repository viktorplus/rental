"""The booking addresses: bookings/ (mine and new), bookings/incoming/, bookings/{pk}/ and its status actions."""

from typing import Any

from django.db.models import QuerySet
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from apps.bookings.constants import CANCELLATION_DEADLINE_DAYS
from apps.bookings.models import Booking
from apps.bookings.permissions import IsBookingLandlord, IsBookingParty
from apps.bookings.serializers import (
    BookingCancelSerializer,
    BookingCreateSerializer,
    BookingQuerySerializer,
    BookingSerializer,
    IncomingBookingQuerySerializer,
)
from apps.bookings.services import BookingService
from apps.common.schema import error_responses
from apps.users.permissions import IsLandlord, IsTenant


@extend_schema_view(
    list=extend_schema(summary=_("My bookings"),
                       description=_("My bookings as a tenant in pages, the latest check-in first; ?state=active "
                                     "(pending and confirmed) or completed."),
                       parameters=[BookingQuerySerializer],
                       responses={200: BookingSerializer(many=True), **error_responses(400, 401, 404)}),
    create=extend_schema(summary=_("Book a listing"),
                         description=_("A new pending booking of a public listing; the night price is the listing "
                                       "price now. An unknown or not public listing 404 listing_not_found, before "
                                       "any check against it. Own listing 403 own_listing, too many pending "
                                       "requests 409 pending_limit_reached, taken dates 409 dates_unavailable."),
                         request=BookingCreateSerializer,
                         responses={201: BookingSerializer, **error_responses(400, 401, 403, 404, 409)}),
    retrieve=extend_schema(summary=_("Show a booking"),
                           description=_("One booking for its tenant or the landlord of its listing: night price, "
                                         "nights, sum, cancellation. Anyone else 403 not_your_booking."),
                           responses={200: BookingSerializer, **error_responses(401, 403, 404)}),
)
class BookingViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.RetrieveModelMixin,
                     viewsets.GenericViewSet):
    """bookings/: my bookings and a new one; bookings/incoming/: bookings of my listings; bookings/{pk}/: one.

    bookings/{pk}/confirm/, reject/, cancel/: the status changes by POST, each with its own permissions and rules.
    """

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
        if self.action in ("confirm", "reject"):
            return [IsLandlord(), IsBookingLandlord()]
        if self.action in ("retrieve", "cancel"):
            return [*super().get_permissions(), IsBookingParty()]
        return super().get_permissions()

    def get_serializer_class(self) -> type[BaseSerializer]:
        """The input serializers for create and cancel; every answer is BookingSerializer."""
        if self.action == "create":
            return BookingCreateSerializer
        if self.action == "cancel":
            return BookingCancelSerializer
        return BookingSerializer

    def get_queryset(self) -> QuerySet[Booking]:
        """Take the bookings from the service: of my listings for incoming, my own otherwise; the query narrows."""
        incoming = self.action == "incoming"
        query_class = IncomingBookingQuerySerializer if incoming else BookingQuerySerializer
        query = query_class(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        state = query.validated_data.get("state")
        if incoming:
            return self.service.list_incoming(self.request.user, state, query.validated_data.get("listing"))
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
        return Response(BookingSerializer(booking, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)

    @extend_schema(summary=_("Bookings of my listings"),
                   description=_("Bookings of my listings in pages: requests that wait for an answer first, in the "
                                 "order they came, then the latest check-in; ?state= as in bookings/, ?listing= "
                                 "leaves one listing."),
                   parameters=[IncomingBookingQuerySerializer],
                   responses={200: BookingSerializer(many=True), **error_responses(400, 401, 403, 404)})
    @action(detail=False)
    def incoming(self, request: Request) -> Response:
        """GET bookings/incoming/: the bookings of the landlord's listings in pages."""
        return self.list(request)

    @extend_schema(summary=_("Confirm a booking"),
                   description=_("The landlord of the listing confirms a pending request. Another status 409 "
                                 "invalid_status_transition, a request past its answer time or its check-in day "
                                 "409 booking_expired."),
                   request=None, responses={200: BookingSerializer, **error_responses(401, 403, 404, 409)})
    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk: str | None = None) -> Response:
        """POST bookings/{pk}/confirm/: the request becomes confirmed."""
        booking = self.service.confirm(self.get_object().pk, request.user)
        return Response(BookingSerializer(booking, context=self.get_serializer_context()).data)

    @extend_schema(summary=_("Reject a booking"),
                   description=_("The landlord of the listing rejects a pending request. Another status 409 "
                                 "invalid_status_transition."),
                   request=None, responses={200: BookingSerializer, **error_responses(401, 403, 404, 409)})
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        """POST bookings/{pk}/reject/: the request becomes rejected."""
        booking = self.service.reject(self.get_object().pk, request.user)
        return Response(BookingSerializer(booking, context=self.get_serializer_context()).data)

    @extend_schema(summary=_("Cancel a booking"),
                   description=format_lazy(_(
                       "A side cancels the booking. The tenant: a pending or confirmed booking until {days} day(s) "
                       "before check-in, the reason is optional. The landlord: a confirmed booking before the check-in "
                       "day, with a reason (400 cancellation_reason_required). Too late 409 "
                       "cancellation_deadline_passed, another status 409 invalid_status_transition."),
                       days=CANCELLATION_DEADLINE_DAYS),
                   responses={200: BookingSerializer, **error_responses(400, 401, 403, 404, 409)})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        """POST bookings/{pk}/cancel/: the booking becomes cancelled, with the reason if given."""
        booking = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking = self.service.cancel(booking.pk, request.user, serializer.validated_data.get("reason", ""))
        return Response(BookingSerializer(booking, context=self.get_serializer_context()).data)
