"""Tests of the review serializers, without HTTP."""

import uuid
from typing import Any

from django.test import TestCase

from apps.common.tests.factories import create_booking, create_listing, create_user
from apps.reviews.constants import COMMENT_MAX_LENGTH
from apps.reviews.models import Review
from apps.reviews.serializers import ReviewCreateSerializer, ReviewSerializer, ReviewUpdateSerializer
from apps.users.constants import TENANT_GROUP


class ReviewCreateSerializerTests(TestCase):
    """Input of a new review: the booking, the rating and the comment."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a tenant, a listing and the tenant's completed booking."""
        cls.tenant = create_user("tenant@example.com", TENANT_GROUP)
        cls.listing = create_listing()
        cls.booking = create_booking(cls.listing, cls.tenant, start_in=-10, nights=3, status="completed")

    def payload(self, **fields: Any) -> dict[str, Any]:
        """Collect the review input for the completed booking."""
        return {"booking": str(self.booking.id), "rating": 5, **fields}

    def errors(self, **fields: Any) -> dict[str, Any]:
        """Return the serializer errors for input that is known to be wrong."""
        serializer = ReviewCreateSerializer(data=self.payload(**fields))
        self.assertFalse(serializer.is_valid())
        return serializer.errors

    def test_valid_without_comment(self) -> None:
        """The comment may be left out; the booking comes back as an object."""
        serializer = ReviewCreateSerializer(data=self.payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["booking"], self.booking)

    def test_rating_range(self) -> None:
        """A rating below 1 or above 5: an error on the rating field."""
        for rating in (0, 6):
            with self.subTest(rating=rating):
                self.assertEqual(list(self.errors(rating=rating)), ["rating"])

    def test_comment_longer_than_limit_is_rejected(self) -> None:
        """A comment longer than the model limit: an error on the comment field."""
        self.assertEqual(list(self.errors(comment="x" * (COMMENT_MAX_LENGTH + 1))), ["comment"])

    def test_unknown_or_not_reviewable_booking_is_field_error(self) -> None:
        """An unknown booking, or one whose status cannot be reviewed: an error on the booking field."""
        pending = create_booking(self.listing, self.tenant, start_in=-20, nights=2)
        cancelled = create_booking(self.listing, self.tenant, start_in=-30, nights=2, status="cancelled")
        for booking_id in (uuid.uuid4(), pending.id, cancelled.id):
            with self.subTest(booking=booking_id):
                self.assertEqual(list(self.errors(booking=str(booking_id))), ["booking"])

    def test_stay_not_over_is_field_error(self) -> None:
        """A confirmed booking whose stay is still ahead: the model rule's error on the booking field."""
        upcoming = create_booking(self.listing, self.tenant, start_in=5, nights=2, status="confirmed")
        errors = self.errors(booking=str(upcoming.id))
        self.assertEqual(errors, {"booking": ["Only a stay that is over can be reviewed"]})

    def test_validated_data_builds_review_that_passes_full_clean(self) -> None:
        """A review built from the validated data passes full_clean() and saves."""
        serializer = ReviewCreateSerializer(data=self.payload(comment="Gut"))
        self.assertTrue(serializer.is_valid(), serializer.errors)
        review = Review(**serializer.validated_data)
        review.full_clean()
        review.save()
        self.assertEqual(self.booking.reviews.get(), review)


class ReviewUpdateSerializerTests(TestCase):
    """Input of a review edit: only the rating and the comment."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a review of a completed booking."""
        tenant = create_user("tenant@example.com", TENANT_GROUP)
        booking = create_booking(create_listing(), tenant, start_in=-10, nights=3, status="completed")
        cls.review = Review.objects.create(booking=booking, rating=3, comment="Ok")

    def test_accepts_rating_and_comment(self) -> None:
        """The rating and the comment are accepted; the booking key in the input is not read."""
        data = {"rating": 4, "comment": "Better", "booking": str(uuid.uuid4())}
        serializer = ReviewUpdateSerializer(self.review, data=data, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data, {"rating": 4, "comment": "Better"})

    def test_comment_longer_than_limit_and_bad_rating_are_rejected(self) -> None:
        """A comment longer than the limit and a rating out of range: errors on their fields."""
        data = {"rating": 6, "comment": "x" * (COMMENT_MAX_LENGTH + 1)}
        serializer = ReviewUpdateSerializer(self.review, data=data, partial=True)
        self.assertFalse(serializer.is_valid())
        self.assertEqual(sorted(serializer.errors), ["comment", "rating"])


class ReviewSerializerTests(TestCase):
    """A review in an API response."""

    def test_author_is_tenant_first_name(self) -> None:
        """The author of a review is the tenant's first name; there is no link to the booking."""
        tenant = create_user("tenant@example.com", TENANT_GROUP)
        booking = create_booking(create_listing(), tenant, start_in=-10, nights=3, status="completed")
        data = ReviewSerializer(Review.objects.create(booking=booking, rating=4, comment="Gut")).data
        self.assertEqual(data["author"], tenant.first_name)
        self.assertNotIn("booking", data)

    def test_all_fields_read_only(self) -> None:
        """A review in a response has no writable field."""
        fields = ReviewSerializer().fields
        self.assertEqual([name for name, field in fields.items() if not field.read_only], [])
