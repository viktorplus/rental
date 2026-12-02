"""Root URL configuration of the project: the admin, the API docs and the app routes under /api/v1/."""

from django.conf import settings
from django.contrib import admin
from django.http import HttpRequest, HttpResponse
from django.urls import include, path, re_path
from django.views.static import serve
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from apps.common.errors.handlers import api_not_found


def media(request: HttpRequest, path: str) -> HttpResponse:
    """Send an uploaded file from MEDIA_ROOT, also with DEBUG=False: the application serves the photos itself."""
    # MEDIA_ROOT is read on each request, not once when the addresses are loaded: tests put files in their own folder.
    return serve(request, path, document_root=settings.MEDIA_ROOT)


# The version in the address: the next API version can be served next to this one without breaking its clients.
urlpatterns = [
    path("admin/", admin.site.urls),
    # Django reads MEDIA_URL as /media/ (with the script prefix); a route is written without the first slash.
    path(f"{settings.MEDIA_URL.lstrip('/')}<path:path>", media, name="media"),

    # The OpenAPI schema and the two pages that show it: Swagger and ReDoc. They describe the whole project,
    # so they live here and not in an app.
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/v1/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/schema/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),

    # Every app keeps its addresses in its own urls.py; new apps include theirs here the same way.
    path("api/v1/", include("apps.common.urls")),
    path("api/v1/", include("apps.listings.urls")),
    path("api/v1/", include("apps.bookings.urls")),
    path("api/v1/", include("apps.reviews.urls")),
    path("api/v1/", include("apps.activity.urls")),
    path("api/v1/auth/", include("apps.users.urls")),

    # Last: any other address under /api/ gets a JSON 404 instead of the Django HTML page.
    re_path(r"^api/", api_not_found),
]
