"""The review addresses: reviews/ (a new review) and reviews/{pk}/ (one edit, one deletion)."""

from typing import Any

from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from apps.common.schema import error_responses
from apps.reviews.constants import REVIEW_WINDOW_DAYS
from apps.reviews.models import Review
from apps.reviews.permissions import CanReview, IsReviewAuthor
from apps.reviews.serializers import ReviewCreateSerializer, ReviewSerializer, ReviewUpdateSerializer
from apps.reviews.services import ReviewService


@extend_schema_view(
    create=extend_schema(summary=_("Write a review"),
                         description=_("The tenant reviews his own stay that is over, within %(days)s days after "
                                       "check-out. Unknown booking 404 booking_not_found, another tenant's booking "
                                       "403 not_your_booking whatever its status, stay not over 409 "
                                       "review_not_allowed, window closed 409 review_window_closed, a live review "
                                       "already 409 review_exists.") % {"days": REVIEW_WINDOW_DAYS},
                         request=ReviewCreateSerializer,
                         responses={201: ReviewSerializer, **error_responses(400, 401, 403, 404, 409)}),
    partial_update=extend_schema(summary=_("Change a review"),
                                 description=_("The author changes the rating and the comment once, within %(days)s "
                                               "days after check-out. Edited already, or a review of the booking "
                                               "deleted before: 409 review_edit_not_allowed; window closed 409 "
                                               "review_window_closed; anyone else 403 not_your_review.")
                                 % {"days": REVIEW_WINDOW_DAYS},
                                 request=ReviewUpdateSerializer,
                                 responses={200: ReviewSerializer, **error_responses(400, 401, 403, 404, 409)}),
    destroy=extend_schema(summary=_("Delete a review"),
                          description=_("The author deletes the review softly, once per booking, within %(days)s "
                                        "days after check-out; a new review of the booking can then be neither "
                                        "edited nor deleted. Deleted once already 409 review_delete_not_allowed.")
                          % {"days": REVIEW_WINDOW_DAYS},
                          responses={204: None, **error_responses(401, 403, 404, 409)}),
)
class ReviewViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                    viewsets.GenericViewSet):
    """reviews/: a new review; reviews/{pk}/: PATCH edits it, DELETE deletes it. The list of reviews is per listing."""

    # No PUT: a review is changed only by fields. PUT gets 405 method_not_allowed.
    http_method_names = ["post", "patch", "delete", "options"]
    # The address takes only a UUID as pk: any other string matches no route and gets the common JSON 404.
    lookup_value_converter = "uuid"
    service = ReviewService()

    def get_permissions(self) -> list[BasePermission]:
        """A new review is for a tenant; a change is for the author (logged in by the default from the settings)."""
        if self.action == "create":
            return [CanReview()]
        return [*super().get_permissions(), IsReviewAuthor()]

    def get_serializer_class(self) -> type[BaseSerializer]:
        """The input serializers; every answer is ReviewSerializer."""
        if self.action == "create":
            return ReviewCreateSerializer
        if self.action == "partial_update":
            return ReviewUpdateSerializer
        return ReviewSerializer

    def get_object(self) -> Review:
        """Take the live review from the service (otherwise 404), then check that the user is its author."""
        review = self.service.get_review(self.kwargs[self.lookup_field])
        self.check_object_permissions(self.request, review)
        return review

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Check the input, create the review through the service and return it: 201."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        review = self.service.create_review(request.user, serializer.validated_data)
        return Response(ReviewSerializer(review).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Check the changed fields, save them through the service and return the review."""
        review = self.get_object()
        serializer = self.get_serializer(review, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        review = self.service.edit_review(review, serializer.validated_data)
        return Response(ReviewSerializer(review).data)

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Delete the review softly through the service: 204 without a body."""
        self.service.delete_review(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)
