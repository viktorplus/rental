"""Registration, login, token refresh and logout: auth/register/, login/, refresh/, logout/."""

from threading import Lock
from typing import Any

from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.views import TokenBlacklistView, TokenObtainPairView, TokenRefreshView

from apps.common.schema import error_responses
from apps.users.models import User
from apps.users.serializers import RegisterSerializer
from apps.users.services import UserService

REGISTRATION_ACCEPTED = _("Registration accepted. Log in with your email and password.")


class AttemptThrottle(ScopedRateThrottle):
    """ScopedRateThrottle for a process with several threads (gunicorn): one attempt is counted at a time.

    The throttle of DRF reads the attempts of an address, checks their number and writes the new one in separate
    steps: requests sent at the same moment would read the same number and all get through.
    """

    lock = Lock()

    def allow_request(self, request: Request, view: APIView) -> bool:
        """Count the attempt while no other thread is counting."""
        with self.lock:
            return super().allow_request(request, view)


class RegisterView(APIView):
    """POST auth/register/: a new user; the response is one sentence, the tokens come from login.

    A free and a taken email get the same 202: the response does not tell whether such a user exists.
    """

    # No token is needed, and an old expired one in the request does not get in the way.
    authentication_classes = []
    permission_classes = [AllowAny]
    # Attempts a minute from one address by the "register" rate in settings; one more gets 429. The limit is
    # counted before the form is read: a free and a taken email are counted alike.
    throttle_classes = [AttemptThrottle]
    throttle_scope = "register"
    service = UserService()

    @extend_schema(
        summary=_("Register"),
        description=_("Registration: the password twice. A free and a taken email get the same 202 without a "
                      "profile; tokens come from login. An attempt over the registration limit in a minute gets "
                      "429, for any email."),
        request=RegisterSerializer,
        responses={202: inline_serializer("RegistrationAccepted", {"detail": serializers.CharField()}),
                   **error_responses(400, 429)},
    )
    def post(self, request: Request) -> Response:
        """Check the form and register the user; the answer does not depend on whether the email is taken."""
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.service.register(serializer.validated_data)
        # 202, not 201: for a taken email nothing is created, and the answer must be the same for both.
        return Response({"detail": REGISTRATION_ACCEPTED}, status=status.HTTP_202_ACCEPTED)


@extend_schema(
    summary=_("Log in"),
    description=_("Login by email and password: a pair of tokens in the body. A wrong password and an unknown "
                  "email get the same 401 no_active_account; an attempt over the login limit in a minute gets 429."),
    responses={200: TokenObtainPairSerializer, **error_responses(400, 401, 429)},
)
class LoginView(TokenObtainPairView):
    """POST auth/login/: email and password give access and refresh tokens in the body.

    A wrong password and an unknown email get one and the same 401 no_active_account.
    """

    # Attempts a minute from one address by the "login" rate in settings; one more gets 429.
    throttle_classes = [AttemptThrottle]
    throttle_scope = "login"


@extend_schema(
    summary=_("Refresh the tokens"),
    description=_("A new token pair for the refresh token from the body; the old refresh token goes to the "
                  "blacklist."),
    responses={200: TokenRefreshSerializer, **error_responses(400, 401)},
)
class RefreshView(TokenRefreshView):  # guard: no limit of its own, a refresh token is signed and cannot be guessed
    """POST auth/refresh/: a new pair; the old refresh token goes to the blacklist (rotation)."""

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Refresh the pair; the token of a deleted user is 401 token_not_valid, as any other bad one."""
        try:
            return super().post(request, *args, **kwargs)
        except User.DoesNotExist as exc:
            raise InvalidToken(_("Token is invalid")) from exc


@extend_schema(
    summary=_("Log out"),
    description=_("Logout: the refresh token from the body goes to the blacklist."),
    responses={204: None, **error_responses(400, 401)},
)
class LogoutView(TokenBlacklistView):  # guard: no limit of its own, a refresh token is signed and cannot be guessed
    """POST auth/logout/: the refresh token from the body goes to the blacklist.

    The access token lives to the end of its ACCESS_TOKEN_LIFETIME: it is stored nowhere, nothing to revoke.
    """

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Blacklist the refresh token: 204; a bad or already revoked one is 401 token_not_valid."""
        super().post(request, *args, **kwargs)
        return Response(status=status.HTTP_204_NO_CONTENT)
