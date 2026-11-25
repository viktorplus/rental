from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.common.tests.factories import create_booking, create_listing, create_user
from apps.reviews.models import Review


def autocomplete_query_count(client, app_label, model_name, field_name):
    params = {"app_label": app_label, "model_name": model_name, "field_name": field_name}
    with CaptureQueriesContext(connection) as queries:
        response = client.get(reverse("admin:autocomplete"), params)
    assert response.status_code == 200, response.status_code
    return len(queries)


class ReviewStrTests(TestCase):

    def test_str_does_not_query_booking_and_listing(self):
        booking = create_booking(create_listing(), create_user("tenant@example.com"))
        Review.objects.create(booking=booking, rating=5)
        review = Review.objects.get()
        with self.assertNumQueries(0):
            str(review)


class BookingAutocompleteQueryTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin")
        cls.listing = create_listing()
        cls.tenant = create_user("tenant@example.com")

    def add_bookings(self, count, offset):
        for i in range(count):
            create_booking(self.listing, self.tenant, start_in=10 + (offset + i) * 5)

    def test_query_count_does_not_grow_with_rows(self):
        self.client.force_login(self.admin)
        self.add_bookings(2, offset=0)
        few = autocomplete_query_count(self.client, "reviews", "review", "booking")
        self.add_bookings(4, offset=2)
        many = autocomplete_query_count(self.client, "reviews", "review", "booking")
        self.assertEqual(few, many)


class ReviewAddInAdminTests(TestCase):

    def setUp(self):
        admin = get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin")
        self.client.force_login(admin)
        self.listing = create_listing()
        self.tenant = create_user("tenant@example.com")

    def post_review(self, booking):
        return self.client.post(reverse("admin:reviews_review_add"), {"booking": booking.pk, "rating": 5})

    def test_pending_booking_is_rejected(self):
        response = self.post_review(create_booking(self.listing, self.tenant, start_in=-5, nights=3))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Only a stay that is over can be reviewed")
        self.assertFalse(Review.objects.exists())

    def test_completed_booking_is_accepted(self):
        response = self.post_review(create_booking(self.listing, self.tenant, start_in=-5, nights=3,
                                                   status="completed"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Review.objects.count(), 1)
