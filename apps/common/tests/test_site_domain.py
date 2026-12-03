"""Tests of SITE_DOMAIN: behind the proxy of the domain Django sees HTTPS and the real address of a visitor."""

import os
import runpy
from typing import Any
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from apps.common.tests.factories import create_landlord, create_listing
from apps.listings.models import ListingPhoto

DOMAIN = "rental.example.com"


def settings_with(domain: str) -> dict[str, Any]:
    """Run config/settings.py with this SITE_DOMAIN and return its settings."""
    with mock.patch.dict(os.environ, {"SITE_DOMAIN": domain}):
        names = runpy.run_path(str(settings.BASE_DIR / "config" / "settings.py"))
    return {name: value for name, value in names.items() if name.isupper()}


def domain_settings() -> dict[str, Any]:
    """Return only the settings that SITE_DOMAIN changes."""
    plain = settings_with("")
    return {name: value for name, value in settings_with(DOMAIN).items() if value != plain.get(name)}


class SiteDomainSettingsTests(SimpleTestCase):
    """What SITE_DOMAIN in .env changes in the settings."""

    def test_domain_turns_on_https_settings(self) -> None:
        """The domain is an allowed host and a trusted origin of the admin forms, its cookies go over HTTPS only."""
        changed = domain_settings()
        self.assertIn(DOMAIN, changed["ALLOWED_HOSTS"])
        self.assertEqual(changed["CSRF_TRUSTED_ORIGINS"], [f"https://{DOMAIN}"])
        self.assertTrue(changed["SESSION_COOKIE_SECURE"] and changed["CSRF_COOKIE_SECURE"])

    def test_empty_domain_trusts_no_proxy(self) -> None:
        """Without a domain nobody stands in front of Django: no header of a request is trusted."""
        plain = settings_with("")
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", plain)
        self.assertEqual(plain["REST_FRAMEWORK"]["NUM_PROXIES"], 0)


class BehindProxyTests(TestCase):
    """Requests as the proxy passes them: its own REMOTE_ADDR, the visitor last in X-Forwarded-For, the scheme."""

    client_class = APIClient

    def setUp(self) -> None:
        """Turn on the settings of the domain and forget the login attempts of other tests."""
        site = override_settings(**domain_settings())
        site.enable()
        self.addCleanup(site.disable)
        cache.clear()

    def login(self, forwarded_for: str) -> int:
        """Send an empty login form through the proxy and return the status code."""
        return self.client.post("/api/v1/auth/login/", {}, format="json", headers={
            "host": DOMAIN, "x-forwarded-proto": "https", "x-forwarded-for": forwarded_for,
        }).status_code

    def test_photo_address_is_https(self) -> None:
        """The page comes over HTTPS: a browser does not load pictures over HTTP into it."""
        listing = create_listing(create_landlord())
        ListingPhoto.objects.create(listing=listing, image="listings/room.png", position=1)
        response = self.client.get(f"/api/v1/listings/{listing.pk}/",
                                   headers={"host": DOMAIN, "x-forwarded-proto": "https"})
        self.assertEqual(response.json()["photos"][0]["url"], f"https://{DOMAIN}/media/listings/room.png")

    def test_forged_forwarded_for_does_not_dodge_the_limit(self) -> None:
        """The limit counts the address the proxy saw, not what the visitor wrote before it; others count apart."""
        limit = int(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["login"].split("/")[0])
        codes = [self.login(f"10.0.0.{number}, 203.0.113.5") for number in range(limit + 1)]
        self.assertEqual(codes, [400] * limit + [429])
        self.assertEqual(self.login("203.0.113.6"), 400)
