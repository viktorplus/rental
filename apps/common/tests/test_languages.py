"""Tests of the answer language: the Accept-Language header chooses it, English is the default."""

from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase
from django.utils import translation
from rest_framework.test import APIClient

from apps.common.choices import Language

UNKNOWN_LISTING = "/api/v1/listings/00000000-0000-4000-8000-000000000000/"


class AnswerLanguageTests(TestCase):
    """One request in three languages; the codes stay the same, only the texts change."""

    client_class = APIClient

    def setUp(self) -> None:
        """Clear the login limit; give the thread its language back afterwards: a request leaves its own one active."""
        cache.clear()
        self.addCleanup(translation.activate, translation.get_language())

    def error(self, language: str, url: str, data: dict[str, Any] | None = None, **headers: str) -> dict[str, Any]:
        """Send a request that fails (POST when there is data) in this language and return the body of the answer."""
        send = self.client.get if data is None else self.client.post
        response = send(url, data, HTTP_ACCEPT_LANGUAGE=language, **headers)
        self.assertGreaterEqual(response.status_code, 400)
        return response.json()

    def test_languages_of_the_stored_texts_are_those_of_the_answers(self) -> None:
        """Every language a request may choose has its place in the translations of texts, and the other way round."""
        self.assertEqual({code for code, _name in settings.LANGUAGES}, set(Language.values))

    def test_error_comes_in_the_language_of_the_request(self) -> None:
        """An unknown listing in ru, de and en; a regional code is its language, an unknown language is English."""
        texts = {"ru": "Объявление не найдено.", "de": "Inserat nicht gefunden.", "en": "Listing not found."}
        for header, language in (("ru", "ru"), ("de", "de"), ("en", "en"), ("de-AT,de;q=0.9", "de"), ("fr", "en"),
                                 ("", "en")):
            with self.subTest(header=header):
                self.assertEqual(self.error(header, UNKNOWN_LISTING),
                                 {"detail": texts[language], "code": "listing_not_found"})

    def test_field_errors_come_in_the_language_of_the_request(self) -> None:
        """A field error is in the language of the request and names no parameter: the site shows it by its label."""
        texts = {"ru": ("Не может быть больше верхней границы.", "Укажите обе даты: заезда и выезда."),
                 "de": ("Darf nicht größer als die Obergrenze sein.", "Geben Sie beide Daten an: Anreise und Abreise."),
                 "en": ("Must not be greater than the upper bound.", "Set both dates: check-in and check-out.")}
        for language, (range_text, dates_text) in texts.items():
            with self.subTest(language=language):
                body = self.error(language, "/api/v1/listings/?price_min=2&price_max=1")
                self.assertEqual((body["code"], body["fields"]), ("invalid", {"price_min": [range_text]}))
                body = self.error(language, "/api/v1/listings/?available_from=2027-02-01")
                self.assertEqual(body["fields"], {"available_to": [dates_text]})
                body = self.error(language, "/api/v1/listings/?available_to=2027-02-01")
                self.assertEqual(body["fields"], {"available_from": [dates_text]})

    def test_request_limit_text_is_whole_in_the_language_of_the_request(self) -> None:
        """Over the login rate the text and its seconds are in the language of the request, not half in English."""
        texts = {"ru": r"^Слишком много запросов\. Повторите через \d+ с\.$",
                 "de": r"^Zu viele Anfragen\. Neuer Versuch in \d+ s möglich\.$",
                 "en": r"^Too many requests\. Try again in \d+ s\.$"}
        rate = int(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["login"].split("/")[0])
        for language, text in texts.items():
            with self.subTest(language=language):
                cache.clear()
                for _ in range(rate):
                    self.error(language, "/api/v1/auth/login/", {})
                body = self.error(language, "/api/v1/auth/login/", {})
                self.assertEqual(body["code"], "throttled")
                self.assertRegex(body["detail"], text)

    def test_errors_of_the_login_library_are_translated(self) -> None:
        """The login library has no "ru" catalog: its texts come from the catalog of the project."""
        wrong = {"email": "nobody@example.com", "password": "wrong"}
        login = {language: self.error(language, "/api/v1/auth/login/", wrong) for language in ("ru", "de", "en")}
        self.assertEqual({body["code"] for body in login.values()}, {"no_active_account"})
        self.assertEqual(login["ru"]["detail"], "Неверный email или пароль.")
        self.assertEqual(len({body["detail"] for body in login.values()}), 3)
        token = self.error("ru", "/api/v1/auth/me/", HTTP_AUTHORIZATION="Bearer broken")
        self.assertEqual(token, {"detail": "Вход устарел. Войдите снова.", "code": "token_not_valid"})

    def test_dates_are_read_alike_in_every_language(self) -> None:
        """A date parameter is ISO only: 02/01/2027 is 400 in each language, not a date in some of them."""
        for language, value in (("en", "02/01/2027"), ("de", "02.01.2027"), ("ru", "02.01.2027")):
            with self.subTest(language=language):
                body = self.error(language, f"/api/v1/listings/?available_from={value}&available_to={value}")
                self.assertEqual(set(body["fields"]), {"available_from", "available_to"})
                self.assertEqual(self.client.get("/api/v1/listings/", HTTP_ACCEPT_LANGUAGE=language).status_code, 200)

    def test_schema_texts_with_values_are_translated(self) -> None:
        """A description with a number in it follows the language of the request, not that of the server start."""
        schemas = [self.client.get("/api/v1/schema/", {"format": "json"}, HTTP_ACCEPT_LANGUAGE=language).json()
                   for language in ("ru", "de", "en")]
        for path in ("/api/v1/reviews/", "/api/v1/bookings/{pk}/cancel/"):
            with self.subTest(path=path):
                self.assertEqual(len({schema["paths"][path]["post"]["description"] for schema in schemas}), 3)
