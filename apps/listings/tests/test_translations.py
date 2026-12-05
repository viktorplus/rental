"""Tests of the listing translations: the translate_listings command, the texts by language and the owner's addresses.

The model is never called: the command gets a fake client.
"""

import json
from datetime import timedelta
from io import StringIO
from typing import Any

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation
from rest_framework.test import APIClient

from apps.common.choices import ORIGINAL_LANGUAGE
from apps.common.constants import AI_RETRY_HOURS
from apps.common.services.gemini import GeminiQuotaExceeded
from apps.common.tests.factories import bearer, create_booking, create_landlord, create_listing, create_tenant
from apps.listings.constants import DESCRIPTION_MAX_LENGTH, TITLE_MAX_LENGTH
from apps.listings.models import Listing, ListingTranslation, up_to_date
from apps.listings.services import ListingService, ListingTranslationService
from apps.listings.tests.test_admin import create_admin, listing_form

# The title on which the fake client answers with a broken text.
BROKEN = "BROKEN"


class FakeClient:
    """A translation client without network: it answers "<language>: <text>" for every language of the schema."""

    model_name = "fake-model"

    def __init__(self, quota: int | None = None) -> None:
        # How many requests the daily limit of the model allows; None - no limit.
        self.quota = quota
        self.requests: list[tuple[str, list[str]]] = []

    def generate_json(self, system_prompt: str, schema: dict[str, Any], payload: dict[str, Any]) -> str:
        """Answer the request like the model does: a JSON text."""
        if self.quota is not None and len(self.requests) >= self.quota:
            raise GeminiQuotaExceeded("daily quota exceeded")
        languages = list(schema["properties"])
        self.requests.append((payload["title"], languages))
        if payload["title"] == BROKEN:
            return '{"en": {"title": ""}}'
        return json.dumps({language: {name: f"{language}: {text}" for name, text in payload.items()}
                           for language in languages})


def translate(client: FakeClient | None = None) -> str:
    """Run translate_listings with the client and return what it printed."""
    out = StringIO()
    call_command("translate_listings", stdout=out, **({"client": client} if client else {}))
    return out.getvalue()


def texts(listing: Listing) -> dict[str, tuple[str, str, bool]]:
    """Return the stored translations: language -> (title, description, written by a machine)."""
    return {item.language: (item.title, item.description, item.is_machine)
            for item in ListingTranslation.objects.filter(listing=listing)}


class TranslateListingsTests(TestCase):
    """The command fills the languages nobody has written and keeps to the text of people."""

    @classmethod
    def setUpTestData(cls) -> None:
        """A public listing without translations."""
        cls.landlord = create_landlord()
        cls.listing = create_listing(owner=cls.landlord, title="Дом", description="Сад")

    def test_empty_languages_are_filled(self) -> None:
        """Every language but the original one gets a machine translation, by one request for the listing."""
        client = FakeClient()
        output = translate(client)
        self.assertEqual(texts(self.listing), {"en": ("en: Дом", "en: Сад", True), "de": ("de: Дом", "de: Сад", True)})
        self.assertEqual(client.requests, [("Дом", ["en", "de"])])
        self.assertIn("Translated: 1, skipped: 0", output)

    def test_text_of_a_person_stays(self) -> None:
        """A translation the owner wrote is not asked for and not changed, even when the original changes."""
        ListingTranslationService().set_translation(self.listing, "de", "Haus", "Garten")
        translate(FakeClient())
        ListingService().update_listing(self.listing, {"title": "Большой дом"})
        client = FakeClient()
        translate(client)
        self.assertEqual(texts(self.listing), {"de": ("Haus", "Garten", False),
                                               "en": ("en: Большой дом", "en: Сад", True)})
        self.assertEqual(client.requests, [("Большой дом", ["en"])])

    def test_machine_translation_follows_the_original_and_only_the_original(self) -> None:
        """A changed description translates the listing again; a changed price or a second run asks nothing."""
        translate(FakeClient())
        ListingService().update_listing(self.listing, {"price": 99})
        client = FakeClient()
        translate(client)
        self.assertEqual(client.requests, [])
        ListingService().update_listing(self.listing, {"description": "Сад и баня"})
        translate(client)
        self.assertEqual(texts(self.listing)["en"], ("en: Дом", "en: Сад и баня", True))

    def test_text_written_while_the_model_answers_stays(self) -> None:
        """The owner writes a translation during the request: the answer of the model does not replace it."""

        class SlowClient(FakeClient):
            """Answers after the owner has saved the German text."""

            def generate_json(client, *args: Any) -> str:  # noqa: N805
                ListingTranslationService().set_translation(self.listing, "de", "Haus", "Garten")
                return super().generate_json(*args)

        translate(SlowClient())
        self.assertEqual(texts(self.listing), {"de": ("Haus", "Garten", False), "en": ("en: Дом", "en: Сад", True)})

    def test_only_public_listings_are_sent(self) -> None:
        """The text of a hidden listing does not leave the project: nobody reads its translation."""
        ListingService().update_listing(self.listing, {"is_active": False})
        client = FakeClient()
        translate(client)
        self.assertEqual(client.requests, [])

    def test_broken_answer_skips_the_listing(self) -> None:
        """An answer without a text leaves its listing for the next run; the others are translated."""
        broken = create_listing(owner=self.landlord, title=BROKEN)
        with self.assertLogs("apps.listings", "WARNING") as logs:
            output = translate(FakeClient())
        self.assertIn(str(broken.pk), logs.output[0])
        self.assertEqual((texts(broken), len(texts(self.listing))), ({}, 2))
        self.assertIn("Translated: 1, skipped: 1", output)

    def test_listing_the_model_failed_on_waits_ai_retry_hours(self) -> None:
        """A listing with a broken answer is not sent again before AI_RETRY_HOURS have passed, then it is."""
        broken = create_listing(owner=self.landlord, title=BROKEN)
        with self.assertLogs("apps.listings", "WARNING"):
            translate(FakeClient())
        client = FakeClient()
        translate(client)
        self.assertEqual(client.requests, [])
        Listing.objects.filter(pk=broken.pk).update(
            translation_failed_at=timezone.now() - timedelta(hours=AI_RETRY_HOURS, minutes=1))
        with self.assertLogs("apps.listings", "WARNING"):
            translate(client)
        self.assertEqual(client.requests, [(BROKEN, ["en", "de"])])

    def test_long_answer_is_cut_to_the_length_of_the_fields(self) -> None:
        """A translation is longer than its original: it is cut to the limits of a listing."""
        ListingService().update_listing(self.listing, {"title": "Д" * TITLE_MAX_LENGTH,
                                                       "description": "С" * DESCRIPTION_MAX_LENGTH})
        translate(FakeClient())
        title, description, _is_machine = texts(self.listing)["en"]
        self.assertEqual((len(title), len(description)), (TITLE_MAX_LENGTH, DESCRIPTION_MAX_LENGTH))

    def test_daily_quota_stops_the_run_without_an_error(self) -> None:
        """When the daily limit is used up, the command says how many listings are left; the next run goes on."""
        create_listing(owner=self.landlord, title="Комната")
        with self.assertLogs("apps.listings", "WARNING"):
            output = translate(FakeClient(quota=1))
        self.assertIn("translated 1, skipped 0, left 1", output)
        self.assertIn("Translated: 1, skipped: 0", translate(FakeClient()))

    def test_without_key_nothing_is_translated(self) -> None:
        """Without GEMINI_API_KEY the command names the variable and ends without an error; the original is shown."""
        self.assertIn("GEMINI_API_KEY", translate())
        self.assertEqual(texts(self.listing), {})


class ListingLanguageApiTests(TestCase):
    """The API shows a listing in the language of the request, and the original where there is no translation."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """A listing with a machine translation into English and the owner's own into German; one without any."""
        cls.landlord = create_landlord()
        cls.plain = create_listing(owner=cls.landlord, title="Комната", description="Тихо")
        cls.listing = create_listing(owner=cls.landlord, title="Дом", description="Сад")
        translate_one = ListingTranslation.objects.create
        translate_one(listing=cls.listing, language="en", title="House", description="Garden garden", is_machine=True,
                      source_hash=cls.listing.text_hash())
        translate_one(listing=cls.listing, language="de", title="Haus", description="Garten am Haus")

    def setUp(self) -> None:
        """Give the thread its language back afterwards: a request leaves its own one active."""
        self.addCleanup(translation.activate, translation.get_language())

    def get(self, url: str, language: str, **headers: str) -> dict[str, Any]:
        """Request an address in this language and return the body of the answer."""
        response = self.client.get(f"/api/v1/{url}", HTTP_ACCEPT_LANGUAGE=language, **headers)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_card_and_lists_are_in_the_language_of_the_request(self) -> None:
        """The card, the catalog, the popular listings and the owner's list show one text for one language."""
        auth = bearer(self.landlord)
        self.client.get(f"/api/v1/listings/{self.listing.pk}/", **bearer(create_tenant()))
        for language, title, description in (("ru", "Дом", "Сад"), ("en", "House", "Garden garden"),
                                             ("de", "Haus", "Garten am Haus"), ("fr", "House", "Garden garden")):
            for url in ("listings/", "listings/my/", "activity/popular-listings/"):
                with self.subTest(language=language, url=url):
                    shown = self.get(url, language, **auth)["results"]
                    self.assertIn((title, description), [(item["title"], item["description"]) for item in shown])
                    self.assertIn("Комната", [item["title"] for item in shown])
            card = self.get(f"listings/{self.listing.pk}/", language)
            self.assertEqual((card["title"], card["description"]), (title, description))

    def test_card_marks_only_a_machine_translation(self) -> None:
        """is_machine_translated is true for the English text only: the German one is the owner's, the rest original."""
        marks = {language: self.get(f"listings/{self.listing.pk}/", language)["is_machine_translated"]
                 for language in ("ru", "en", "de")}
        self.assertEqual(marks, {"ru": False, "en": True, "de": False})
        self.assertIs(self.get(f"listings/{self.plain.pk}/", "en")["is_machine_translated"], False)

    def test_machine_translation_of_a_changed_text_is_not_shown(self) -> None:
        """After an edit in the admin the card is the original until the next run; the owner's own German stays."""
        self.client.force_login(create_admin())
        response = self.client.post(reverse("admin:listings_listing_change", args=[self.listing.pk]),
                                    listing_form(self.listing, title="Большой дом"))
        self.assertEqual(response.status_code, 302)
        for language, title, is_machine in (("en", "Большой дом", False), ("de", "Haus", False)):
            with self.subTest(language=language):
                card = self.get(f"listings/{self.listing.pk}/", language)
                self.assertEqual((card["title"], card["is_machine_translated"]), (title, is_machine))
        translate(FakeClient())
        self.assertEqual(self.get(f"listings/{self.listing.pk}/", "en")["title"], "en: Большой дом")

    def test_search_finds_a_translated_word_once(self) -> None:
        """A word of any translation finds its listing, one time, with the count of visits as it was."""
        self.client.get(f"/api/v1/listings/{self.listing.pk}/", **bearer(create_tenant()))
        for word in ("garden", "garten", "haus", "Сад"):
            with self.subTest(word=word):
                body = self.get(f"listings/?search={word}", "ru")
                self.assertEqual([(item["title"], item["views_count"]) for item in body["results"]], [("Дом", 1)])
                self.assertEqual(body["count"], 1)

    def test_search_skips_an_outdated_machine_translation(self) -> None:
        """After a change of the original the search and the card leave out the same texts: the machine ones."""
        Listing.objects.filter(pk=self.listing.pk).update(title="Большой дом")
        listing = Listing.objects.get(pk=self.listing.pk)
        found = {word: self.get(f"listings/?search={word}", "ru")["count"] for word in ("garden", "garten", "Большой")}
        self.assertEqual(found, {"garden": 0, "garten": 1, "Большой": 1})
        shown = [item for item in listing.translations.all() if not listing.is_outdated(item)]
        self.assertEqual(list(listing.translations.filter(up_to_date())), shown)

    def test_booking_names_the_listing_in_the_language_of_the_request(self) -> None:
        """listing_title of a booking follows the language as the listing does."""
        tenant = create_tenant()
        create_booking(self.listing, tenant)
        titles = [self.get("bookings/", language, **bearer(tenant))["results"][0]["listing_title"]
                  for language in ("ru", "en", "de")]
        self.assertEqual(titles, ["Дом", "House", "Haus"])

    def test_new_listing_waits_for_no_translation(self) -> None:
        """Creating a listing asks the model for nothing: the answer is the original in any language."""
        city = self.listing.address.city_id
        response = self.client.post("/api/v1/listings/", {
            "title": "Студия", "description": "Светлая", "price": "50.00", "rooms": 1, "housing_type": "studio",
            "address": {"city": str(city), "street": "Neue Straße", "house_number": "1", "postal_code": "10119"},
        }, format="json", HTTP_ACCEPT_LANGUAGE="de", **bearer(self.landlord))
        self.assertEqual((response.status_code, response.json()["title"]), (201, "Студия"))
        self.assertEqual(ListingTranslation.objects.filter(listing_id=response.json()["id"]).count(), 0)


class ListingTranslationApiTests(TestCase):
    """The owner reads, writes and deletes the translations of a listing; the access is that of its photos."""

    client_class = APIClient

    @classmethod
    def setUpTestData(cls) -> None:
        """A public listing with a machine translation into English."""
        cls.landlord = create_landlord()
        cls.listing = create_listing(owner=cls.landlord, title="Дом", description="Сад")
        ListingTranslation.objects.create(listing=cls.listing, language="en", title="Home", description="Yard",
                                          is_machine=True, source_hash="old")
        cls.url = f"/api/v1/listings/{cls.listing.pk}/translations/"

    def put(self, language: str, **data: str) -> tuple[int, dict[str, Any]]:
        """Write a translation as the owner; return the status and the body."""
        response = self.client.put(f"{self.url}{language}/", data, format="json", **bearer(self.landlord))
        return response.status_code, response.json()

    def test_owner_replaces_a_machine_translation(self) -> None:
        """PUT over a machine text is 200 and makes it the owner's: the next run of the command leaves it."""
        mine = {"language": "en", "title": "House", "description": "Garden", "is_machine": False}
        self.assertEqual(self.put("en", title="House", description="Garden"), (200, mine))
        translate(FakeClient())
        shown = self.client.get(self.url, **bearer(self.landlord)).json()
        self.assertEqual(shown, [{"language": "de", "title": "de: Дом", "description": "de: Сад", "is_machine": True},
                                 mine])

    def test_owner_writes_a_new_translation_and_deletes_it(self) -> None:
        """PUT into an empty language is 201; DELETE is 204 and the listing shows the original again; then 404."""
        self.assertEqual(self.put("de", title="Haus", description="Garten")[0], 201)
        answers = [self.client.delete(f"{self.url}de/", **bearer(self.landlord)) for _time in range(2)]
        self.assertEqual([answer.status_code for answer in answers], [204, 404])
        self.assertEqual(answers[1].json()["code"], "translation_not_found")
        self.assertEqual(list(texts(self.listing)), ["en"])

    def test_wrong_input_is_400(self) -> None:
        """An empty or too long text, a missing field, the original or an unknown language: 400 under its field."""
        table = [
            ("en", {"title": "", "description": "Garden"}, "title"),
            ("en", {"title": "House"}, "description"),
            ("en", {"title": "x" * (TITLE_MAX_LENGTH + 1), "description": "Garden"}, "title"),
            ("en", {"title": "House", "description": "x" * (DESCRIPTION_MAX_LENGTH + 1)}, "description"),
            (ORIGINAL_LANGUAGE, {"title": "Дом", "description": "Сад"}, "language"),
            ("fr", {"title": "Maison", "description": "Jardin"}, "language"),
        ]
        for language, data, field in table:
            with self.subTest(language=language, field=field):
                status, body = self.put(language, **data)
                self.assertEqual((status, body["code"], list(body["fields"])), (400, "invalid", [field]))

    def test_access_is_that_of_the_photos(self) -> None:
        """For each visitor every translation address answers with the status and the code of deleting a photo."""
        hidden = create_listing(owner=self.landlord, is_active=False)
        visitors = {"guest": {}, "tenant": bearer(create_tenant()),
                    "landlord": bearer(create_landlord("other@example.com"))}
        data = {"title": "House", "description": "Garden"}
        for listing in (self.listing, hidden):
            url = f"/api/v1/listings/{listing.pk}/"
            for name, auth in visitors.items():
                with self.subTest(visitor=name, hidden=listing is hidden):
                    photo = self.client.delete(f"{url}photos/{listing.pk}/", **auth)
                    answers = [self.client.get(f"{url}translations/", **auth),
                               self.client.put(f"{url}translations/en/", data, format="json", **auth),
                               self.client.delete(f"{url}translations/en/", **auth)]
                    self.assertIn(photo.status_code, (401, 403, 404))
                    self.assertEqual([(answer.status_code, answer.json()["code"]) for answer in answers],
                                     [(photo.status_code, photo.json()["code"])] * 3)
