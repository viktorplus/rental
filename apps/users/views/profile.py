"""The profile of the logged-in user and the landlord role: auth/me/ and auth/become-landlord/."""

from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.permissions import IsTenant
from apps.users.serializers import ProfileUpdateSerializer, UserSerializer
from apps.users.services import UserService

user_service = UserService()


class MeView(APIView):
    """GET auth/me/: who I am and my roles; PATCH: a new first and last name. Permissions come from the settings."""

    @extend_schema(description=_("The profile of the logged-in user."), responses=UserSerializer)
    def get(self, request: Request) -> Response:
        """Return the profile."""
        return Response(UserSerializer(request.user).data)

    @extend_schema(description=_("Change the first and last name; other keys are ignored."),
                   request=ProfileUpdateSerializer, responses=UserSerializer)
    def patch(self, request: Request) -> Response:
        """Check the new names, save them through the service and return the profile."""
        serializer = ProfileUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = user_service.update_profile(request.user, serializer.validated_data)
        return Response(UserSerializer(user).data)


# @permission_classes replaces the default permissions: not logged in is 401, logged in without the tenant role 403.
@extend_schema(description=_("A tenant becomes a landlord too; a repeated request gets the same answer."),
               request=None, responses=UserSerializer)
@api_view(["POST"])
@permission_classes([IsTenant])
def become_landlord(request: Request) -> Response:
    """Add the user to the landlord group and return the profile."""
    return Response(UserSerializer(user_service.become_landlord(request.user)).data)
