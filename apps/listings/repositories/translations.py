"""Database queries for listing translations."""

from django.db.models import QuerySet

from apps.listings.models import Listing, ListingTranslation


class ListingTranslationRepository:
    """Queries for translations: it knows the ORM, but neither HTTP nor the rules of the project."""

    def of_listing(self, listing: Listing) -> QuerySet[ListingTranslation]:
        """Return the translations of the listing by the language code."""
        return ListingTranslation.objects.filter(listing=listing)

    def get(self, listing: Listing, language: str) -> ListingTranslation | None:
        """Return the translation of the listing into this language, or None."""
        return self.of_listing(listing).filter(language=language).first()

    def save(self, translation: ListingTranslation) -> ListingTranslation:
        """Save a new or a changed translation."""
        translation.save()
        return translation

    def delete(self, translation: ListingTranslation) -> None:
        """Erase the translation."""
        translation.delete()
