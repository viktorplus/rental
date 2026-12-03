"""A photo of a listing and the rules of its file."""

import uuid

from django.core.exceptions import ValidationError
from django.core.files import File
from django.db import models
from django.utils.translation import gettext_lazy as _
from PIL import Image

from apps.common.models import BaseModel
from apps.listings.constants import (
    MAX_PHOTO_PIXELS,
    MAX_PHOTO_REQUEST_SIZE,
    MAX_PHOTO_SIZE,
    MAX_PHOTO_SIZE_MB,
    MAX_PHOTOS,
    PHOTO_FORMATS,
    PHOTO_SUFFIXES,
)


def photo_path(photo: "ListingPhoto", filename: str) -> str:
    """Put the file under listings/<listing id>/ with a random name and the suffix of its picture format.

    The name of the sent file is not kept, its suffix neither: a PNG sent as a.pdf is stored and served as .png.
    """
    return f"listings/{photo.listing_id}/{uuid.uuid4().hex}{PHOTO_SUFFIXES.get(picture_format(photo.image), '')}"


def picture_format(file: File) -> str | None:
    """Return the format of the picture in the file, or None when it is not a whole picture of PHOTO_FORMATS.

    Image.open() reads only the header. A file of another format is refused by it: decoding an EPS would start
    Ghostscript. A picture of more than MAX_PHOTO_PIXELS pixels is refused before it is decoded too: a small file must
    not unpack into hundreds of megabytes. verify() checks the structure of the file (the chunks and checksums of
    a PNG); it is not a decoder and lets a cut JPEG through, so load() on a second opening decodes every pixel and
    refuses a picture of any format that ends too early.
    """
    file.seek(0)
    try:
        with Image.open(file, formats=PHOTO_FORMATS) as picture:
            if picture.width * picture.height > MAX_PHOTO_PIXELS:
                return None
            picture.verify()
            # A JPEG with more than one frame (phones add them) is MPO for Pillow; every program reads it as a JPEG.
            kind = "JPEG" if picture.format == "MPO" else picture.format
        # verify() leaves the opened picture unusable: load() needs a new one.
        file.seek(0)
        with Image.open(file, formats=PHOTO_FORMATS) as picture:
            picture.load()
        return kind
    # Pillow has no common error for a broken file: a cut one is an OSError, a wrong PNG chunk a SyntaxError, ValueError
    # or IndexError, a picture of more than twice Image.MAX_IMAGE_PIXELS a DecompressionBombError.
    except Exception:
        return None
    finally:
        # The file is read again when it is saved: back to its start.
        file.seek(0)


def photo_too_large() -> ValidationError:
    """Return the error of a photo over MAX_PHOTO_SIZE: one text for a large file and for a large request."""
    return ValidationError(_("The photo is larger than %(size)s MB."), params={"size": MAX_PHOTO_SIZE_MB},
                           code="photo_too_large")


def validate_photo_request_size(size: int) -> None:
    """Refuse an upload request of more than MAX_PHOTO_REQUEST_SIZE bytes: the file cannot fit, the body is not read."""
    if size > MAX_PHOTO_REQUEST_SIZE:
        raise ValidationError({"image": photo_too_large()})


def validate_photo_size(file: File) -> None:
    """Refuse a file larger than MAX_PHOTO_SIZE."""
    if file.size > MAX_PHOTO_SIZE:
        raise photo_too_large()


def validate_photo_format(file: File) -> None:
    """Refuse a file that Pillow does not read as a picture of one of PHOTO_FORMATS within MAX_PHOTO_PIXELS."""
    if picture_format(file) not in PHOTO_FORMATS:
        raise ValidationError(_("Send a picture of at most %(megapixels)s megapixels in one of the formats: "
                                "%(formats)s."),
                              params={"megapixels": MAX_PHOTO_PIXELS // 1_000_000, "formats": ", ".join(PHOTO_FORMATS)},
                              code="photo_format")


class ListingPhoto(BaseModel):
    """A photo of a listing: the file lies in MEDIA_ROOT, the row keeps its name and its place in the card.

    The photo goes with its listing only when the listing row is erased (CASCADE). A softly deleted listing keeps its
    photos: the listing is not shown, so its photos are not shown either.
    """

    listing = models.ForeignKey("listings.Listing", on_delete=models.CASCADE, related_name="photos",
                                verbose_name=_("listing"))
    image = models.ImageField(_("image"), upload_to=photo_path, validators=[validate_photo_size, validate_photo_format])
    # The order in the card: the smaller, the earlier. A new photo comes after the last one.
    position = models.PositiveSmallIntegerField(_("position"))

    class Meta:
        db_table = "listing_photos"
        verbose_name = _("Listing photo")
        verbose_name_plural = _("Listing photos")
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["listing", "position"], name="unique_listing_photo_position"),
        ]

    def __str__(self) -> str:
        return self.image.name

    def clean(self) -> None:
        """Check a new photo: the listing has fewer than MAX_PHOTOS photos."""
        super().clean()
        if not self._state.adding or not self.listing_id:
            return
        if ListingPhoto.objects.filter(listing_id=self.listing_id).count() >= MAX_PHOTOS:
            raise ValidationError({"image": ValidationError(_("A listing has at most %(count)s photos."),
                                                            params={"count": MAX_PHOTOS}, code="too_many_photos")})
