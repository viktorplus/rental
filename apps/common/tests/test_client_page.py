"""Tests of the client page: the built React page is served from the site root next to the API."""

import tempfile
from pathlib import Path

from django.test import TestCase, override_settings


class ClientPageTests(TestCase):
    """WhiteNoise serves WHITENOISE_ROOT (client/dist/ of npm run build) from /; the API keeps its addresses."""

    def setUp(self) -> None:
        """Put a small build in a temporary folder and point WHITENOISE_ROOT at it."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "index.html").write_text("<div id=root></div>", encoding="utf-8")
        (self.root / "assets").mkdir()
        (self.root / "assets" / "index.js").write_text("console.log(1)", encoding="utf-8")
        # WhiteNoise reads its settings when the middleware is built: a new test client builds it again.
        settings = override_settings(WHITENOISE_ROOT=self.root)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client = self.client_class()

    def test_root_is_the_client_page(self) -> None:
        """/ answers 200 with index.html of the build."""
        response = self.client.get("/")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"<div id=root></div>", b"".join(response.streaming_content))

    def test_assets_of_the_build_are_served(self) -> None:
        """The scripts of the page are served at /assets/..."""
        response = self.client.get("/assets/index.js")
        # The answer holds the file open until it is closed; Windows does not delete an open file.
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"].split(";")[0], "text/javascript")

    def test_api_addresses_are_not_taken_by_the_page(self) -> None:
        """The API still answers under /api/v1/, an unknown API address is still the JSON 404."""
        self.assertEqual(self.client.get("/api/v1/health/").status_code, 200)
        response = self.client.get("/api/v1/no-such-thing/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response["Content-Type"], "application/json")
