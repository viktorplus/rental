"""Tests of listing photos: upload and delete by the owner, the checks of the file, the photos of the card."""

import io
import os
import secrets
import shutil
import tempfile
import threading
import time
import uuid
import zlib
from io import StringIO
from pathlib import Path
from typing import Any
from unittest import mock, skipUnless

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from PIL import Image, PngImagePlugin
from rest_framework.test import APIClient

from apps.common.tests.factories import bearer, create_landlord, create_listing
from apps.listings.constants import (
    MAX_PHOTO_PIXELS,
    MAX_PHOTO_REQUEST_SIZE,
    MAX_PHOTO_SIZE,
    MAX_PHOTOS,
    PHOTO_FORMATS,
)
from apps.listings.models import Listing, ListingPhoto
from apps.listings.repositories import ListingPhotoRepository
from apps.listings.services import ListingPhotoService
from apps.users.models import User

MEGABYTE = 1024 * 1024


def image_file(name: str = "room.png", kind: str = "PNG", padding: int = 0) -> SimpleUploadedFile:
    """Return an uploaded 8x8 picture of this Pillow format; padding adds zero bytes after the picture."""
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "teal").save(buffer, kind)
    return SimpleUploadedFile(name, buffer.getvalue() + b"\0" * padding)


def plain_picture(pixels: int) -> bytes:
    """Return a small PNG of one colour with this many pixels: a file of kilobytes whatever the number."""
    buffer = io.BytesIO()
    Image.new("1", (pixels // 1000, 1000)).save(buffer, "PNG")
    return buffer.getvalue()


def broken_pictures() -> dict[str, bytes]:
    """Return files that are no whole picture Pillow may decode, by name.

    The first half of a 64x64 picture of grey noise in every format of PHOTO_FORMATS: its header is whole, its pixels
    are not. And a few kilobytes of PNG that unpack into many megabytes: Pillow itself opens the one just over
    MAX_PHOTO_PIXELS, over twice Image.MAX_IMAGE_PIXELS its open() raises DecompressionBombError.
    """
    pictures = {}
    for kind in PHOTO_FORMATS:
        buffer = io.BytesIO()
        Image.effect_noise((64, 64), 64).convert("RGB").save(buffer, kind)
        pictures[f"cut {kind}"] = buffer.getvalue()[:len(buffer.getvalue()) // 2]
    pictures["over MAX_PHOTO_PIXELS"] = plain_picture(MAX_PHOTO_PIXELS + 1000)
    pictures["over the limit of Pillow"] = plain_picture(3 * Image.MAX_IMAGE_PIXELS)
    return pictures


def png_with_chunk(kind: bytes, data: bytes) -> bytes:
    """Return a whole PNG with one more chunk after its pixels: Pillow reads such a chunk only when it decodes."""
    buffer = io.BytesIO()
    PngImagePlugin.putchunk(buffer, kind, data)
    picture = image_file().read()
    # The last 12 bytes of a PNG are its end chunk.
    return picture[:-12] + buffer.getvalue() + picture[-12:]


class UnreadBody(io.RawIOBase):
    """A request body that fails the test as soon as anything reads it."""

    def read(self, size: int = -1) -> bytes:
        """Fail: the body was not to be read."""
        raise AssertionError("the request body was read")


def stored_photo(listing: Listing, position: int) -> ListingPhoto:
    """Save a photo of the listing at this position straight to the database and the media folder."""
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "navy").save(buffer, "PNG")
    return ListingPhoto.objects.create(listing=listing, position=position,
                                       image=ContentFile(buffer.getvalue(), name="square.png"))


class PhotoTestCase(TestCase):
    """The common start: a temporary media folder, a verified landlord with a public listing and another landlord."""

    client_class = APIClient

    @classmethod
    def setUpClass(cls) -> None:
        """Send every file of these tests to a temporary folder that is removed afterwards."""
        cls.media = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.media, ignore_errors=True)
        cls.enterClassContext(override_settings(MEDIA_ROOT=cls.media))
        super().setUpClass()

    @classmethod
    def setUpTestData(cls) -> None:
        """Create the owner with a public listing and another verified landlord."""
        cls.owner = create_landlord()
        cls.other = create_landlord("other@example.com")
        cls.listing = create_listing(owner=cls.owner)

    def upload(self, user: User, listing_id: Any, file: Any) -> Any:
        """Send POST listings/{pk}/photos/ with the file in the image field as this user."""
        return self.client.post(f"/api/v1/listings/{listing_id}/photos/", {"image": file}, format="multipart",
                                **bearer(user))

    def image_error(self, response: Any) -> str:
        """Check the 400 with the error on the image field and return its text."""
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], "invalid")
        return " ".join(response.json()["fields"]["image"])


class PhotoUploadTests(PhotoTestCase):
    """POST listings/{pk}/photos/: the owner adds photos, a wrong file is 400 under fields.image."""

    def test_owner_uploads_photos_one_after_another(self) -> None:
        """201 with id, url and position; the next photo takes the next position; the file is on disk."""
        first = self.upload(self.owner, self.listing.pk, image_file())
        second = self.upload(self.owner, self.listing.pk, image_file("balcony.jpg", "JPEG"))
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        self.assertEqual(set(first.json()), {"id", "url", "position"})
        self.assertEqual([first.json()["position"], second.json()["position"]], [0, 1])
        photo = ListingPhoto.objects.get(pk=first.json()["id"])
        self.assertTrue(first.json()["url"].startswith("http://testserver/media/"))
        self.assertTrue(first.json()["url"].endswith(photo.image.name))
        self.assertTrue((Path(self.media) / photo.image.name).is_file())

    def test_webp_is_accepted(self) -> None:
        """Every format of PHOTO_FORMATS is taken, WebP too."""
        self.assertEqual(self.upload(self.owner, self.listing.pk, image_file("room.webp", "WEBP")).status_code, 201)

    def test_not_a_picture_is_400(self) -> None:
        """A text file named .png is not a picture."""
        text = self.image_error(self.upload(self.owner, self.listing.pk, SimpleUploadedFile("room.png", b"hello")))
        self.assertIn("image", text)
        self.assertFalse(ListingPhoto.objects.exists())

    def test_broken_picture_is_400(self) -> None:
        """A cut PNG, JPEG or WebP and a picture of more than MAX_PHOTO_PIXELS: 400, no photo row."""
        for name, content in broken_pictures().items():
            with self.subTest(name):
                self.image_error(self.upload(self.owner, self.listing.pk, SimpleUploadedFile("room.png", content)))
                self.assertFalse(ListingPhoto.objects.exists())

    def test_broken_picture_is_refused_by_the_model_too(self) -> None:
        """The check is in the model: the service, and any other way past the serializer, refuses a broken picture."""
        whole = image_file().read()
        pictures = {"cut 8x8 PNG": whole[:-12], **broken_pictures()}
        for name, content in pictures.items():
            with self.subTest(name):
                with self.assertRaises(ValidationError) as ctx:
                    ListingPhotoService().add_photo(self.listing, SimpleUploadedFile("room.png", content))
                self.assertEqual(set(ctx.exception.message_dict), {"image"})
                self.assertFalse(ListingPhoto.objects.exists())

    def test_largest_picture_is_accepted_and_the_error_of_a_larger_one_names_the_limit(self) -> None:
        """MAX_PHOTO_PIXELS pixels are taken; the text of the refusal gives the limit in megapixels."""
        largest, larger = (SimpleUploadedFile("room.png", plain_picture(pixels))
                           for pixels in (MAX_PHOTO_PIXELS, MAX_PHOTO_PIXELS + 1000))
        self.assertEqual(self.upload(self.owner, self.listing.pk, largest).status_code, 201)
        self.assertIn(f"{MAX_PHOTO_PIXELS // 1_000_000} megapixels",
                      self.image_error(self.upload(self.owner, self.listing.pk, larger)))

    def test_picture_of_another_format_is_400(self) -> None:
        """A GIF is a picture, but not one of PHOTO_FORMATS; the text names the formats."""
        text = self.image_error(self.upload(self.owner, self.listing.pk, image_file("room.gif", "GIF")))
        for kind in PHOTO_FORMATS:
            self.assertIn(kind, text)

    def test_picture_of_another_format_is_not_decoded(self) -> None:
        """An EPS is refused by its header: decoding one would start Ghostscript."""
        with mock.patch("PIL.EpsImagePlugin.Ghostscript") as ghostscript:
            self.image_error(self.upload(self.owner, self.listing.pk, image_file("room.png", "EPS")))
        ghostscript.assert_not_called()

    def test_jpeg_with_several_frames_is_stored_as_jpg(self) -> None:
        """A phone may add a second frame to a JPEG: Pillow names such a file MPO, it is taken as a JPEG."""
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), "teal").save(buffer, "MPO", save_all=True, append_images=[Image.new("RGB", (4, 4))])
        response = self.upload(self.owner, self.listing.pk, SimpleUploadedFile("room.jpg", buffer.getvalue()))
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.json()["url"].endswith(".jpg"), response.json()["url"])

    def test_png_with_a_wrong_chunk_after_the_pixels_is_400(self) -> None:
        """A compressed text of more than PngImagePlugin.MAX_TEXT_CHUNK bytes and an empty colour profile."""
        text = b"comment\0\0" + zlib.compress(b"a" * (PngImagePlugin.MAX_TEXT_CHUNK + 1))
        for kind, data in ((b"zTXt", text), (b"iCCP", b"")):
            with self.subTest(chunk=kind):
                picture = SimpleUploadedFile("room.png", png_with_chunk(kind, data))
                self.image_error(self.upload(self.owner, self.listing.pk, picture))

    def test_file_larger_than_the_limit_is_400(self) -> None:
        """One byte over MAX_PHOTO_SIZE is refused; the text gives the limit in megabytes."""
        text = self.image_error(self.upload(self.owner, self.listing.pk, image_file(padding=MAX_PHOTO_SIZE)))
        self.assertIn(f"{MAX_PHOTO_SIZE // MEGABYTE} MB", text)

    def test_request_over_the_limit_is_400_before_its_body_is_read(self) -> None:
        """A Content-Length over MAX_PHOTO_REQUEST_SIZE gets the answer of a too large file; the body stays unread."""
        response = self.client.generic(
            "POST", f"/api/v1/listings/{self.listing.pk}/photos/", content_type="multipart/form-data; boundary=x",
            CONTENT_LENGTH=str(MAX_PHOTO_REQUEST_SIZE + 1), **{"wsgi.input": UnreadBody()}, **bearer(self.owner))
        self.assertIn(f"{MAX_PHOTO_SIZE // MEGABYTE} MB", self.image_error(response))

    def test_suffix_of_the_file_follows_the_picture_not_the_name(self) -> None:
        """A PNG sent as a.pdf is stored with .png and served as image/png."""
        response = self.upload(self.owner, self.listing.pk, image_file("a.pdf"))
        self.assertEqual(response.status_code, 201, response.content)
        name = ListingPhoto.objects.get(pk=response.json()["id"]).image.name
        self.assertTrue(name.endswith(".png"), name)
        self.assertEqual(self.client.get(f"/media/{name}")["Content-Type"], "image/png")

    def test_photo_over_the_limit_of_the_listing_is_400(self) -> None:
        """With MAX_PHOTOS photos the listing takes no more; the text gives the limit."""
        for position in range(MAX_PHOTOS):
            stored_photo(self.listing, position)
        text = self.image_error(self.upload(self.owner, self.listing.pk, image_file()))
        self.assertIn(str(MAX_PHOTOS), text)
        self.assertEqual(self.listing.photos.count(), MAX_PHOTOS)

    def test_json_body_is_415(self) -> None:
        """The photo comes as multipart/form-data only."""
        response = self.client.post(f"/api/v1/listings/{self.listing.pk}/photos/", {}, format="json",
                                    **bearer(self.owner))
        self.assertEqual(response.status_code, 415)

    def test_schema_asks_for_a_file_in_the_upload_and_gives_an_address_in_the_answer(self) -> None:
        """Swagger shows a file chooser for image (binary); the photo in a response stays an address (uri)."""
        schema = self.client.get("/api/v1/schema/", {"format": "json"}).json()["components"]["schemas"]
        self.assertEqual(schema["ListingPhotoUploadRequest"]["properties"]["image"]["format"], "binary")
        self.assertEqual(schema["ListingPhoto"]["properties"]["url"]["format"], "uri")


class PhotoAccessTests(PhotoTestCase):
    """Who may upload and delete: the order of the checks is the order of a listing edit (ADR 0035)."""

    def test_another_landlord_gets_403_before_the_file_is_checked(self) -> None:
        """A public listing of someone else: 403 even with a wrong file, nothing is saved."""
        response = self.upload(self.other, self.listing.pk, SimpleUploadedFile("room.png", b"hello"))
        self.assertEqual((response.status_code, response.json()["code"]), (403, "permission_denied"))
        self.assertFalse(ListingPhoto.objects.exists())

    def test_listing_the_user_may_not_see_is_404(self) -> None:
        """Another's hidden listing, an own deleted one and an unknown pk: 404 listing_not_found."""
        hidden = create_listing(owner=self.other, is_active=False)
        deleted = create_listing(owner=self.owner)
        deleted.delete()
        cases = [(self.owner, hidden.pk), (self.owner, deleted.pk), (self.owner, uuid.uuid4())]
        for user, listing_id in cases:
            with self.subTest(listing=listing_id):
                response = self.upload(user, listing_id, SimpleUploadedFile("room.png", b"hello"))
                self.assertEqual((response.status_code, response.json()["code"]), (404, "listing_not_found"))

    def test_owner_uploads_to_own_hidden_listing(self) -> None:
        """A hidden listing is still the owner's: 201."""
        hidden = create_listing(owner=self.owner, is_active=False)
        self.assertEqual(self.upload(self.owner, hidden.pk, image_file()).status_code, 201)


class PhotoDeleteTests(PhotoTestCase):
    """DELETE listings/{pk}/photos/{photo_pk}/: the owner removes a photo and its file."""

    def delete(self, user: User, listing_id: Any, photo_id: Any) -> Any:
        """Send DELETE listings/{pk}/photos/{photo_pk}/ as this user."""
        return self.client.delete(f"/api/v1/listings/{listing_id}/photos/{photo_id}/", **bearer(user))

    def test_owner_deletes_photo_and_its_file(self) -> None:
        """204; the row is gone and, after the commit, the file too."""
        photo = stored_photo(self.listing, 0)
        path = Path(self.media) / photo.image.name
        self.assertTrue(path.is_file())
        with self.captureOnCommitCallbacks(execute=True):
            response = self.delete(self.owner, self.listing.pk, photo.pk)
        self.assertEqual(response.status_code, 204)
        self.assertFalse(ListingPhoto.objects.filter(pk=photo.pk).exists())
        self.assertFalse(path.exists())

    def test_unknown_photo_or_photo_of_another_listing_is_404(self) -> None:
        """The photo is looked for among the photos of this listing only: 404 photo_not_found."""
        foreign = stored_photo(create_listing(owner=self.other), 0)
        for photo_id in (uuid.uuid4(), foreign.pk):
            with self.subTest(photo=photo_id):
                response = self.delete(self.owner, self.listing.pk, photo_id)
                self.assertEqual((response.status_code, response.json()["code"]), (404, "photo_not_found"))
        self.assertTrue(ListingPhoto.objects.filter(pk=foreign.pk).exists())

    def test_another_landlord_gets_403(self) -> None:
        """Someone else's public listing: 403, the photo stays."""
        photo = stored_photo(self.listing, 0)
        self.assertEqual(self.delete(self.other, self.listing.pk, photo.pk).status_code, 403)
        self.assertTrue(ListingPhoto.objects.filter(pk=photo.pk).exists())


class PhotoCardTests(PhotoTestCase):
    """The photos in the listing card and the files behind their addresses."""

    def test_card_lists_photos_by_position(self) -> None:
        """photos: id, url, position, ordered by position whatever the order of upload."""
        later, earlier = stored_photo(self.listing, 5), stored_photo(self.listing, 1)
        photos = self.client.get(f"/api/v1/listings/{self.listing.pk}/").json()["photos"]
        self.assertEqual([photo["id"] for photo in photos], [str(earlier.pk), str(later.pk)])
        self.assertEqual(photos[0], {"id": str(earlier.pk), "position": 1,
                                     "url": f"http://testserver/media/{earlier.image.name}"})

    def test_catalog_gives_the_first_photo_as_cover(self) -> None:
        """cover: the address of the photo with the smallest position; null for a listing without photos."""
        create_listing(owner=self.other, title="No photos")
        stored_photo(self.listing, 5)
        first = stored_photo(self.listing, 1)
        covers = {item["id"]: item["cover"] for item in self.client.get("/api/v1/listings/").json()["results"]}
        self.assertEqual(covers.pop(str(self.listing.pk)), f"http://testserver/media/{first.image.name}")
        self.assertEqual(list(covers.values()), [None])

    def test_deleted_listing_is_not_shown_with_its_photos(self) -> None:
        """A softly deleted listing is 404; its photo rows stay in the database with it."""
        stored_photo(self.listing, 0)
        self.listing.delete()
        self.assertEqual(self.client.get(f"/api/v1/listings/{self.listing.pk}/").status_code, 404)
        self.assertEqual(ListingPhoto.objects.filter(listing=self.listing).count(), 1)

    @override_settings(DEBUG=False)
    def test_media_files_are_served_without_debug(self) -> None:
        """The address of a photo opens with DEBUG=False, as on a server."""
        photo = stored_photo(self.listing, 0)
        response = self.client.get(f"/media/{photo.image.name}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), (Path(self.media) / photo.image.name).read_bytes())

    def test_photos_go_with_a_hard_deleted_listing(self) -> None:
        """Erasing the listing row erases its photo rows (CASCADE)."""
        stored_photo(self.listing, 0)
        self.listing.hard_delete()
        self.assertFalse(ListingPhoto.objects.exists())


class SeedPhotoTests(PhotoTestCase):
    """seed gives every demo listing photos; seed --clear takes the old files away."""

    def seed(self, *args: str) -> None:
        """Run seed with DEBUG on and a random password, quietly."""
        with override_settings(DEBUG=True), mock.patch.dict(os.environ,
                                                            {"SEED_USER_PASSWORD": secrets.token_urlsafe(16)}):
            call_command("seed", *args, stdout=StringIO())

    def test_every_listing_gets_photos_and_clear_removes_the_files(self) -> None:
        """Every demo listing has JPEG photos; after --clear and the commit only the new files are left."""
        with self.captureOnCommitCallbacks(execute=True):
            self.seed("--clear")
        first = {Path(self.media) / photo.image.name for photo in ListingPhoto.objects.all()}
        self.assertFalse(Listing.objects.filter(photos__isnull=True).exists())
        self.assertTrue(all(path.is_file() for path in first))
        with Image.open(next(iter(first))) as photo:
            self.assertEqual(photo.format, "JPEG")

        with self.captureOnCommitCallbacks(execute=True):
            self.seed("--clear")
        self.assertFalse(any(path.exists() for path in first))
        self.assertTrue(all((Path(self.media) / photo.image.name).is_file() for photo in ListingPhoto.objects.all()))


class SlowPositionRepository(ListingPhotoRepository):
    """next_position() waits: the second upload comes to the count of photos while the first one is still open."""

    def next_position(self, listing: Listing) -> int:
        """Return the next position half a second later."""
        result = super().next_position(listing)
        time.sleep(0.5)
        return result


@skipUnless(connection.vendor == "mysql", "SQLite has no row locks: SELECT ... FOR UPDATE is a MySQL test")
class ConcurrentPhotoTests(TransactionTestCase):
    """Two uploads at the same moment: the listing row lock keeps the number of photos at MAX_PHOTOS."""

    # The test clears the tables after itself; the groups and permissions of the data migrations come back.
    serialized_rollback = True

    def test_two_uploads_at_once_do_not_pass_the_limit(self) -> None:
        """One photo short of MAX_PHOTOS, two uploads at once: one is saved, the other gets too_many_photos."""
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=media))
        listing = create_listing(owner=create_landlord())
        for position in range(MAX_PHOTOS - 1):
            stored_photo(listing, position)
        barrier, results = threading.Barrier(2), []

        def upload() -> None:
            try:
                barrier.wait()
                ListingPhotoService(SlowPositionRepository()).add_photo(listing, image_file())
                results.append("created")
            except ValidationError as error:
                results.append(error.error_dict["image"][0].code)
            finally:
                connection.close()  # every thread has its own connection to the database

        threads = [threading.Thread(target=upload) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["created", "too_many_photos"])
        self.assertEqual(ListingPhoto.objects.filter(listing=listing).count(), MAX_PHOTOS)
