"""Addresses of the activity app; config/urls.py includes them under /api/v1/."""

from rest_framework.routers import SimpleRouter

from apps.activity.views import PopularListingViewSet, PopularSearchViewSet

# SimpleRouter, as in apps/listings/urls.py: no API root page.
router = SimpleRouter(use_regex_path=False)
router.register("activity/popular-searches", PopularSearchViewSet, basename="popular-search")
router.register("activity/popular-listings", PopularListingViewSet, basename="popular-listing")

urlpatterns = router.urls
