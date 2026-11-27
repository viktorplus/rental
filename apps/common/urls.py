"""Addresses of the common app; config/urls.py includes them under /api/v1/."""

from django.urls import path

from apps.common.views import health

urlpatterns = [
    path("health/", health, name="health"),
]
