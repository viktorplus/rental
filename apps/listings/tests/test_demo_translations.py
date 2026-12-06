"""Tests of the demo translations: seed writes the demo listings in every language, the model is not asked for them."""

import re

from django.test import TestCase

from apps.common.choices import TRANSLATION_LANGUAGES
from apps.common.demo.people import demo_users
from apps.common.demo.texts import DESCRIPTIONS, TITLES, TRANSLATED
from apps.common.tests.test_seed import seed
from apps.listings.models import Listing, ListingTranslation, up_to_date
from apps.listings.tests.test_translations import FakeClient, translate

LANGUAGES = {language.value for language in TRANSLATION_LANGUAGES}
CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)
PLACEHOLDERS = re.compile(r"\{\w+\}")


class DemoTranslationsTests(TestCase):
    """After seed every demo listing has a machine translation into each language, made from its current text."""

    def assert_every_listing_translated(self) -> None:
        """Every demo listing has one shown translation per language of TRANSLATION_LANGUAGES, none outdated."""
        listings = Listing.objects.filter(owner__in=demo_users())
        self.assertTrue(listings.exists())
        for listing in listings:
            with self.subTest(listing=listing.title):
                self.assertEqual(set(listing.translations.values_list("language", flat=True)), LANGUAGES)
        translations = ListingTranslation.objects.filter(listing__in=listings)
        self.assertEqual(translations.count(), listings.count() * len(LANGUAGES))
        self.assertEqual(translations.filter(up_to_date()).count(), translations.count())

    def test_seed_writes_every_language_with_the_hash_of_the_original(self) -> None:
        """A fresh seed: no language is missing, every translation is a machine one of the current text."""
        seed()
        self.assert_every_listing_translated()
        self.assertFalse(ListingTranslation.objects.filter(is_machine=False).exists())

    def test_translate_listings_asks_the_model_nothing_for_demo_listings(self) -> None:
        """translate_listings after seed sends no request: the public demo listings are translated already.

        A demo listing without translations whose title its owner has changed is no demo text: the next seed leaves
        it alone and translate_listings asks the model for it, as for any listing.
        """
        seed()
        self.assertTrue(Listing.objects.filter(is_active=True).exists())
        client = FakeClient()
        self.assertIn("Translated: 0, skipped: 0.", translate(client))
        self.assertEqual(client.requests, [])
        changed = Listing.objects.filter(owner__in=demo_users(), is_active=True).first()
        changed.translations.all().delete()
        changed.title = "Sunny flat by the park"
        changed.save()
        seed()
        self.assertFalse(changed.translations.exists())
        self.assertIn("Translated: 1, skipped: 0.", translate(client))
        self.assertEqual([title for title, _ in client.requests], [changed.title])
        self.assertEqual(changed.translations.filter(up_to_date(), is_machine=True).count(), len(LANGUAGES))

    def test_second_seed_adds_the_missing_languages_and_doubles_nothing(self) -> None:
        """Demo listings of an earlier seed without translations get them; the owner's own text stays as it is."""
        seed()
        own = ListingTranslation.objects.filter(language="en").first()
        ListingTranslation.objects.exclude(pk=own.pk).delete()
        ListingTranslation.objects.filter(pk=own.pk).update(title="My own title", is_machine=False, source_hash="")
        seed()
        self.assertEqual(ListingTranslation.objects.get(pk=own.pk).title, "My own title")
        self.assert_every_listing_translated()
        before = ListingTranslation.objects.count()
        seed()
        self.assertEqual(ListingTranslation.objects.count(), before)


class DemoTextsTests(TestCase):
    """The English and German demo texts are translations of the Russian ones, element by element."""

    def test_every_language_has_every_text_in_the_same_order(self) -> None:
        """One set of texts per translation language; the same housing types and the same number of descriptions."""
        self.assertEqual(set(TRANSLATED), LANGUAGES)
        for language, texts in TRANSLATED.items():
            with self.subTest(language=language):
                self.assertEqual(texts["titles"].keys(), TITLES.keys())
                self.assertEqual({kind: len(items) for kind, items in texts["descriptions"].items()},
                                 {kind: len(items) for kind, items in DESCRIPTIONS.items()})

    def test_texts_are_translated_not_copied(self) -> None:
        """No Cyrillic letter, the placeholders of the Russian title kept, no text the same in two places."""
        written = []
        for language, texts in TRANSLATED.items():
            for kind, title in TITLES.items():
                with self.subTest(language=language, kind=kind):
                    self.assertEqual(sorted(PLACEHOLDERS.findall(texts["titles"][kind])),
                                     sorted(PLACEHOLDERS.findall(title)))
            written += texts["titles"].values()
            written += [text for items in texts["descriptions"].values() for text in items]
        self.assertEqual([text for text in written if CYRILLIC.search(text)], [])
        self.assertEqual(len(set(written)), len(written))
