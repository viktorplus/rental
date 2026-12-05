"""Registration, the mail links, login, token refresh and logout.

Addresses: auth/register/, confirm-email/, password-reset/, password-reset/confirm/, login/, refresh/, logout/.
"""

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
from apps.users.serializers import (
    ConfirmEmailSerializer,
    PasswordResetRequestSerializer,
    PasswordResetSerializer,
    RegisterSerializer,
)
from apps.users.services import UserService

REGISTRATION_ACCEPTED = _("Registration accepted. Open the link in the mail to confirm the email, then log in.")
EMAIL_CONFIRMED = _("Email confirmed. Log in with your email and password.")
PASSWORD_RESET_ACCEPTED = _("If an active account has this email, a link to set a new password has been sent to it.")
PASSWORD_CHANGED = _("Password changed. Log in with the new password.")


def site_url(request: Request) -> str:
    """The root of the site the request came to, "https://rental.example.com/": the mail links lead there.

    ALLOWED_HOSTS decides which host names are accepted, so a request cannot make the link point to another site.
    """
    return request.build_absolute_uri("/")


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


class OpenFormView(APIView):
    """An open address that takes a form: no login, and attempts a minute from one address by its throttle_scope.

    The limit is counted before the form is read: every email, free or taken, is counted alike.
    """

    # No token is needed, and an old expired one in the request does not get in the way.
    authentication_classes = []
    permission_classes = [AllowAny]
    # Attempts a minute from one address by the rate of throttle_scope in settings; one more gets 429.
    throttle_classes = [AttemptThrottle]
    service = UserService()


class RegisterView(OpenFormView):
    """POST auth/register/: a new user waiting for the confirmation of the email; the answer is one sentence.

    A free and a taken email get the same 202: the response does not tell whether such a user exists.
    """

    throttle_scope = "register"

    @extend_schema(
        summary=_("Register"),
        description=_("Registration: the password twice. A free and a taken email get the same 202 without a "
                      "profile. A new user gets a mail with a link to confirm the email and may log in after it; a "
                      "second registration before the confirmation replaces the data and sends a new link; the "
                      "owner of a confirmed email gets a link to a new password instead. An attempt over the "
                      "registration limit in a minute gets 429, for any email."),
        request=RegisterSerializer,
        responses={202: inline_serializer("RegistrationAccepted", {"detail": serializers.CharField()}),
                   **error_responses(400, 429)},
    )
    def post(self, request: Request) -> Response:
        """Check the form and register the user; the answer does not depend on whether the email is taken."""
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.service.register(serializer.validated_data, site_url(request))
        # 202, not 201: for a taken email nothing is created, and the answer must be the same for both.
        return Response({"detail": REGISTRATION_ACCEPTED}, status=status.HTTP_202_ACCEPTED)


class ConfirmEmailView(OpenFormView):
    """POST auth/confirm-email/: the token of the mail link and the password confirm the email; then login works."""

    throttle_scope = "confirm_email"

    @extend_schema(
        summary=_("Confirm the email"),
        description=_("The token comes from the link of the confirmation mail, "
                      "https://<site>/#/confirm-email?token=<token>: the part after token=; the page of the site sends "
                      "it here itself, from Swagger or Postman copy it from the link. With it goes the password given "
                      "at the registration: the link proves the mailbox, the password proves the registration. A link "
                      "works once and for EMAIL_CONFIRMATION_HOURS. A used, broken, foreign or expired token and a "
                      "wrong password get the same 400 invalid_token; an attempt over the limit in a minute gets "
                      "429."),
        request=ConfirmEmailSerializer,
        responses={200: inline_serializer("EmailConfirmed", {"detail": serializers.CharField()}),
                   **error_responses(400, 429)},
    )
    def post(self, request: Request) -> Response:
        """Confirm the email of the token's user."""
        serializer = ConfirmEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.service.confirm_email(serializer.validated_data["token"], serializer.validated_data["password"])
        return Response({"detail": EMAIL_CONFIRMED})


class PasswordResetView(OpenFormView):
    """POST auth/password-reset/: a link to a new password goes to the email, if an active user has it.

    Any email gets the same 202: the response does not tell whether such a user exists.
    """

    throttle_scope = "password_reset"

    @extend_schema(
        summary=_("Ask for a new password"),
        description=_("Any email gets the same 202. An active user with this email, confirmed or not, gets a mail "
                      "with a link to a new password, https://<site>/#/new-password?token=<token>; it works once and "
                      "for PASSWORD_RESET_MINUTES. This address and auth/password-reset/confirm/ share one limit; an "
                      "attempt over it in a minute gets 429."),
        request=PasswordResetRequestSerializer,
        responses={202: inline_serializer("PasswordResetAccepted", {"detail": serializers.CharField()}),
                   **error_responses(400, 429)},
    )
    def post(self, request: Request) -> Response:
        """Mail the link if there is someone to mail it to; the answer is the same in every case."""
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.service.request_password_reset(serializer.validated_data["email"], site_url(request))
        return Response({"detail": PASSWORD_RESET_ACCEPTED}, status=status.HTTP_202_ACCEPTED)


class PasswordResetConfirmView(OpenFormView):
    """POST auth/password-reset/confirm/: the token of the reset link and a new password twice."""

    throttle_scope = "password_reset"

    @extend_schema(
        summary=_("Set a new password"),
        description=_("The token comes from the link of the mail, https://<site>/#/new-password?token=<token>: the "
                      "part after token=. The password twice, checked as at registration (400 on password2 or "
                      "password). The new password confirms the email too and logs the user out everywhere: every "
                      "refresh token goes to the blacklist. A used, broken, foreign or expired token gets 400 "
                      "invalid_token; an attempt over the limit in a minute gets 429."),
        request=PasswordResetSerializer,
        responses={200: inline_serializer("PasswordChanged", {"detail": serializers.CharField()}),
                   **error_responses(400, 429)},
    )
    def post(self, request: Request) -> Response:
        """Check the token and the passwords, then set the new password."""
        serializer = PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.service.reset_password(serializer.validated_data["token"], serializer.validated_data["password"])
        return Response({"detail": PASSWORD_CHANGED})


@extend_schema(
    summary=_("Log in"),
    description=_("Login by email and password: a pair of tokens in the body. A wrong password, an unknown email, "
                  "an email not confirmed yet and an account turned off get the same 401 no_active_account; an "
                  "attempt over the login limit in a minute gets 429."),
    responses={200: TokenObtainPairSerializer, **error_responses(400, 401, 429)},
)
class LoginView(TokenObtainPairView):
    """POST auth/login/: email and password give access and refresh tokens in the body.

    A wrong password, an unknown or unconfirmed email and an account turned off get one and the same 401
    no_active_account (the rule is apps.users.auth.can_log_in).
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
