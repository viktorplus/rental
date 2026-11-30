"""Registration, login, token refresh and logout: auth/register/, login/, refresh/, logout/."""

from typing import Any

from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import Serializer
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenBlacklistView, TokenObtainPairView, TokenRefreshView

from apps.users.constants import REFRESH_COOKIE
from apps.users.serializers import RegisterSerializer
from apps.users.services import UserService
from apps.users.views.cookies import delete_jwt_cookies, set_jwt_cookies

REGISTRATION_ACCEPTED = _("Registration accepted. Log in with your email and password.")


class RegisterView(APIView):
    """POST auth/register/: a new user; the response is one sentence, the tokens come from login.

    A free and a taken email get the same 202: the response does not tell whether such a user exists.
    """

    # No token is needed, and an old expired one in the request does not get in the way.
    authentication_classes = []
    permission_classes = [AllowAny]
    service = UserService()

    @extend_schema(
        description=_("Registration: the password twice. A free and a taken email get the same 202 without a "
                      "profile; tokens come from login."),
        request=RegisterSerializer,
        responses={202: inline_serializer("RegistrationAccepted", {"detail": serializers.CharField()})},
    )
    def post(self, request: Request) -> Response:
        """Check the form and register the user; the answer does not depend on whether the email is taken."""
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.service.register(serializer.validated_data)
        # 202, not 201: for a taken email nothing is created, and the answer must be the same for both.
        return Response({"detail": REGISTRATION_ACCEPTED}, status=status.HTTP_202_ACCEPTED)


@extend_schema(description=_("Login by email and password: a pair of tokens in the body and in HttpOnly cookies."))
class LoginView(TokenObtainPairView):
    """POST auth/login/: email and password give access and refresh tokens, in the body and in cookies.

    A wrong password and an unknown email get one and the same 401 no_active_account.
    """

    # 10 login attempts a minute from one address (the "login" rate in settings), the 11th gets 429.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Check the email and password, then copy the tokens into cookies."""
        return set_jwt_cookies(super().post(request, *args, **kwargs))


class RefreshFromCookieMixin:
    """Take the refresh token from the body, and if it is not there, from the refresh_token cookie.

    Postman sends the token in the body; a browser cannot: its cookie is HttpOnly, page scripts cannot read it.
    """

    request: Request

    def get_serializer(self, *args: Any, **kwargs: Any) -> Serializer:
        """Give the serializer the refresh token from the body or from the cookie."""
        data = kwargs.get("data", {})
        if not (isinstance(data, dict) and data.get("refresh")) and REFRESH_COOKIE in self.request.COOKIES:
            kwargs["data"] = {"refresh": self.request.COOKIES[REFRESH_COOKIE]}
        return super().get_serializer(*args, **kwargs)


@extend_schema(description=_("A new token pair for a refresh token from the body or the refresh_token cookie; "
                             "the old refresh token goes to the blacklist."))
class RefreshView(RefreshFromCookieMixin, TokenRefreshView):
    """POST auth/refresh/: a new pair; the old refresh token goes to the blacklist (rotation)."""

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Check the refresh token, then copy the new tokens into cookies."""
        return set_jwt_cookies(super().post(request, *args, **kwargs))


@extend_schema(
    description=_("Logout: the refresh token from the body or the refresh_token cookie goes to the blacklist, "
                  "the cookies are deleted."),
    responses={204: None},
)
class LogoutView(RefreshFromCookieMixin, TokenBlacklistView):
    """POST auth/logout/: the refresh token goes to the blacklist, both cookies are deleted.

    The access token lives to the end of its 15 minutes: it is not stored anywhere, so there is nothing to revoke.
    """

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Blacklist the refresh token: 204; a bad or already revoked one is 401 token_not_valid."""
        super().post(request, *args, **kwargs)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def finalize_response(self, request: Request, response: Response, *args: Any, **kwargs: Any) -> Response:
        """Delete both cookies in any answer, the 401 included: after logout the browser keeps no tokens."""
        # DRF passes every response through here, also the one the error handler made from an exception.
        return delete_jwt_cookies(super().finalize_response(request, response, *args, **kwargs))
