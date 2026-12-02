"""Database queries for listing photos and the removal of their files."""

from functools import partial
from uuid import UUID

from django.db import transaction
from django.db.models import Max

from apps.listings.models import Listing, ListingPhoto


class ListingPhotoRepository:
    """Queries for photos: it knows the ORM and the file storage, but neither HTTP nor the rules of the project."""

    def next_position(self, listing: Listing) -> int:
        """Return the position after the last photo of the listing; 0 for the first photo."""
        last = ListingPhoto.objects.filter(listing=listing).aggregate(last=Max("position"))["last"]
        return 0 if last is None else last + 1

    def get_of_listing(self, listing: Listing, photo_id: UUID) -> ListingPhoto | None:
        """Return the photo with this pk among the photos of this listing, or None."""
        return ListingPhoto.objects.filter(listing=listing, pk=photo_id).first()

    def create(self, photo: ListingPhoto) -> ListingPhoto:
        """Save a new photo: the storage writes the file, the row keeps its name."""
        photo.save()
        return photo

    def delete(self, photo: ListingPhoto) -> None:
        """Erase the photo row and, once the transaction is committed, its file."""
        photo.delete()
        # The file goes after the commit: a rolled back deletion keeps a row whose file is still there.
        transaction.on_commit(partial(photo.image.storage.delete, photo.image.name))
