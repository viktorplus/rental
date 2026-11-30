"""The HttpOnly cookies with the JWT tokens: login and refresh set them, logout deletes them."""

from django.conf import settings
from rest_framework.response import Response
from rest_framework_simplejwt.settings import api_settings

from apps.users.constants import ACCESS_COOKIE, REFRESH_COOKIE

# httponly: page scripts cannot read the cookie; samesite="Lax": the browser does not attach it to a POST from
# another site; secure: only over HTTPS (JWT_COOKIE_SECURE from .env, False on runserver without HTTPS).
COOKIE_OPTIONS = {"httponly": True, "samesite": "Lax", "path": "/"}


def set_jwt_cookies(response: Response) -> Response:
    """Put the access and refresh tokens of the response body into cookies that live as long as the tokens."""
    lifetimes = {ACCESS_COOKIE: ("access", api_settings.ACCESS_TOKEN_LIFETIME),
                 REFRESH_COOKIE: ("refresh", api_settings.REFRESH_TOKEN_LIFETIME)}
    for cookie, (key, lifetime) in lifetimes.items():
        response.set_cookie(cookie, response.data[key], max_age=int(lifetime.total_seconds()),
                            secure=settings.JWT_COOKIE_SECURE, **COOKIE_OPTIONS)
    return response


def delete_jwt_cookies(response: Response) -> Response:
    """Delete both cookies: the browser gets them empty with max-age=0, with the same path and samesite."""
    for cookie in (ACCESS_COOKIE, REFRESH_COOKIE):
        response.delete_cookie(cookie, path=COOKIE_OPTIONS["path"], samesite=COOKIE_OPTIONS["samesite"])
    return response
