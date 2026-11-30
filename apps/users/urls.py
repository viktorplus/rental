"""Addresses of the users app; config/urls.py includes them under /api/v1/auth/."""

from django.urls import path

from apps.users.views import LoginView, LogoutView, MeView, RefreshView, RegisterView, become_landlord

urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path("login/", LoginView.as_view(), name="login"),
    path("refresh/", RefreshView.as_view(), name="refresh"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("me/", MeView.as_view(), name="me"),
    path("become-landlord/", become_landlord, name="become-landlord"),
]
