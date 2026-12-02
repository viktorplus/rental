"""Addresses of the bookings app; config/urls.py includes them under /api/v1/."""

from rest_framework.routers import SimpleRouter

from apps.bookings.views import BookingViewSet

# SimpleRouter, as in apps/listings/urls.py: no API root page. path() patterns, so the pk takes the uuid converter.
router = SimpleRouter(use_regex_path=False)
router.register("bookings", BookingViewSet, basename="booking")

urlpatterns = router.urls
