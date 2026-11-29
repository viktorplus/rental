"""Addresses of the listings app; config/urls.py includes them under /api/v1/."""

from rest_framework.routers import SimpleRouter

from apps.listings.views import CityViewSet, LandViewSet, ListingViewSet

# The router builds the addresses of a ViewSet itself: listings/ for the list and listings/{pk}/ for one listing.
# SimpleRouter, not DefaultRouter: no API root page at /api/v1/ (it would list only a part of the addresses);
# the way into the API is Swagger at /api/v1/docs/.
# use_regex_path=False: the addresses are path() patterns, so ListingViewSet can take its pk with the uuid converter.
router = SimpleRouter(use_regex_path=False)
router.register("locations/lands", LandViewSet, basename="land")
router.register("locations/cities", CityViewSet, basename="city")
router.register("listings", ListingViewSet, basename="listing")

urlpatterns = router.urls
