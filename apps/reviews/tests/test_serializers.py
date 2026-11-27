from django.test import TestCase

from apps.common.tests.factories import create_booking, create_listing, create_user
from apps.reviews.models import Review
from apps.reviews.serializers import ReviewCreateSerializer, ReviewSerializer


class ReviewSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = create_user("tenant@example.com")
        cls.booking = create_booking(create_listing(), cls.tenant, start_in=-10, nights=3, status="completed")

    def test_rating_range(self):
        for rating in (0, 6):
            with self.subTest(rating=rating):
                serializer = ReviewCreateSerializer(data={"booking": str(self.booking.id), "rating": rating})
                self.assertFalse(serializer.is_valid())
                self.assertEqual(list(serializer.errors), ["rating"])

    def test_valid_without_comment(self):
        serializer = ReviewCreateSerializer(data={"booking": str(self.booking.id), "rating": 5})
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_author_is_tenant_first_name(self):
        review = Review.objects.create(booking=self.booking, rating=4, comment="Gut")
        data = ReviewSerializer(review).data
        self.assertEqual(data["author"], self.tenant.first_name)
        self.assertNotIn("booking", data)

    def test_all_fields_read_only(self):
        fields = ReviewSerializer().fields
        self.assertEqual([name for name, field in fields.items() if not field.read_only], [])
