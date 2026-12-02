"""Addresses of the reviews app; config/urls.py includes them under /api/v1/."""

from rest_framework.routers import SimpleRouter

from apps.reviews.views import ReviewViewSet

# SimpleRouter, as in apps/listings/urls.py: no API root page.
router = SimpleRouter(use_regex_path=False)
router.register("reviews", ReviewViewSet, basename="review")

urlpatterns = router.urls
