"""Login by cookie: the access_token cookie becomes the Authorization header that JWTAuthentication reads."""

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import AccessToken

from apps.users.constants import ACCESS_COOKIE


class JWTCookieMiddleware:
    """If the request has no Authorization header but a live access_token cookie, put the cookie into the header.

    An expired or broken cookie is left out: the request goes on without login, so open addresses answer 200 and
    closed ones 401 not_authenticated. The middleware does not refresh the token: auth/refresh/ does.
    A header sent by the client wins over the cookie.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Copy a live cookie into the header before the view, then pass the request on."""
        token = request.COOKIES.get(ACCESS_COOKIE)
        if token and "HTTP_AUTHORIZATION" not in request.META and self.is_live(token):
            # "Bearer": the header type from SIMPLE_JWT["AUTH_HEADER_TYPES"].
            request.META["HTTP_AUTHORIZATION"] = f"{api_settings.AUTH_HEADER_TYPES[0]} {token}"
        return self.get_response(request)

    @staticmethod
    def is_live(token: str) -> bool:
        """Tell whether the token is an access token with a valid signature that has not expired yet."""
        # A header with a dead token would make JWTAuthentication answer 401 even on an address open to everyone.
        try:
            AccessToken(token)
        except TokenError:
            return False
        return True
