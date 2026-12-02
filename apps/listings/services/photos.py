"""The listing photo service."""

import logging
from uuid import UUID

from django.core.files import File
from django.db import transaction

from apps.listings.errors import PhotoNotFoundError
from apps.listings.models import Listing, ListingPhoto
from apps.listings.repositories import ListingPhotoRepository, ListingRepository

logger = logging.getLogger(__name__)


class ListingPhotoService:
    """Photo rules: the view has already found the listing and checked its owner; the file rules are in the model."""

    def __init__(self, repository: ListingPhotoRepository | None = None,
                 listing_repository: ListingRepository | None = None) -> None:
        # The repositories are passed in from outside: a test can substitute its own.
        self.repository = repository or ListingPhotoRepository()
        self.listing_repository = listing_repository or ListingRepository()

    def add_photo(self, listing: Listing, image: File) -> ListingPhoto:
        """Add the photo after the last one; over MAX_PHOTOS or a wrong file is a ValidationError on image."""
        with transaction.atomic():
            # The listing row is locked: two uploads at the same moment count the photos one after the other.
            self.listing_repository.get_for_update(listing.pk)
            photo = ListingPhoto(listing=listing, image=image, position=self.repository.next_position(listing))
            photo.full_clean()
            self.repository.create(photo)
        logger.info("Photo %s added to listing %s", photo.pk, listing.pk)
        return photo

    def delete_photo(self, listing: Listing, photo_id: UUID) -> None:
        """Delete a photo of this listing with its file; a photo the listing does not have is PhotoNotFoundError."""
        photo = self.repository.get_of_listing(listing, photo_id)
        if photo is None:
            raise PhotoNotFoundError()
        self.repository.delete(photo)
        logger.info("Photo %s of listing %s deleted", photo_id, listing.pk)
