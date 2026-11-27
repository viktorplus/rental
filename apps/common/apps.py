"""Configuration of the common app."""

from django.apps import AppConfig


class CommonConfig(AppConfig):
    """Shared abstract models of the project; the app has no tables of its own."""

    name = "apps.common"
