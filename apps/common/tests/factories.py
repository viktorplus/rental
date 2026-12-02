"""Test factories: short functions that create ready objects for the checks."""

from datetime import timedelta
from itertools import count
from typing import Any

from django.contrib.auth.models import Group, Permission
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from apps.bookings.models import Booking
from apps.listings.models import Address, City, Land, Listing
from apps.reviews.models import Review
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User

_house_numbers = count(1)


def bearer(user: User) -> dict[str, str]:
    """Return the Authorization header with a fresh access token of the user."""
    return {"HTTP_AUTHORIZATION": f"Bearer {RefreshToken.for_user(user).access_token}"}


def create_user(email: str, *groups: str, **fields: Any) -> User:
    """Create a user named Test User and add them to the groups with the given names."""
    user = User.objects.create_user(email=email, **{"first_name": "Test", "last_name": "User", **fields})
    for name in groups:
        user.groups.add(Group.objects.get(name=name))
    return user


def create_landlord(email: str = "verified@example.com") -> User:
    """Create a landlord whom the admin has already verified: only such a landlord's listings are public."""
    return create_user(email, LANDLORD_GROUP, landlord_verified_at=timezone.now())


def create_tenant(email: str = "tenant@example.com") -> User:
    """Create a tenant: a user in the tenant group, the role that may book."""
    return create_user(email, TENANT_GROUP)


def create_staff(email: str, *permissions: str) -> User:
    """Create an admin staff member named Staff User with the given permissions as "app.codename" strings."""
    staff = User.objects.create_user(email=email, first_name="Staff", last_name="User", is_staff=True)
    for permission in permissions:
        app_label, codename = permission.split(".")
        staff.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
    return staff


def create_address(street: str = "Torstraße", house_number: str | None = None, apartment: str = "") -> Address:
    """Create an address in Berlin; by default the house number comes from a counter so addresses never clash."""
    land, _ = Land.objects.get_or_create(name="Berlin")
    city, _ = City.objects.get_or_create(land=land, name="Berlin")
    return Address.objects.create(street=street, house_number=house_number or str(next(_house_numbers)),
                                  apartment=apartment, postal_code="10119", city=city)


def create_listing(owner: User | None = None, address: Address | None = None, **fields: Any) -> Listing:
    """Create a listing; by default the owner is a new landlord owner@example.com and the address is new."""
    data = {"title": "Altbau in Mitte", "description": "Hell", "price": 80, "rooms": 2, "housing_type": "apartment"}
    return Listing.objects.create(owner=owner or create_user("owner@example.com", LANDLORD_GROUP),
                                  address=address or create_address(), **{**data, **fields})


def booking_data(listing: Listing, tenant: User, start_in: int = 10, nights: int = 3, **fields: Any) -> dict[str, Any]:
    """Collect booking fields: check-in start_in days from today, the night price copied from the listing."""
    start = timezone.localdate() + timedelta(days=start_in)
    return {"listing": listing, "tenant": tenant, "start_date": start, "end_date": start + timedelta(days=nights),
            "price_per_night": listing.price, **fields}


def create_booking(listing: Listing, tenant: User, start_in: int = 10, nights: int = 3, **fields: Any) -> Booking:
    """Create and save a booking from the booking_data fields."""
    return Booking.objects.create(**booking_data(listing, tenant, start_in, nights, **fields))


def create_review(booking: Booking, **fields: Any) -> Review:
    """Create a review of the booking: rating 5 and no comment unless given."""
    return Review.objects.create(booking=booking, **{"rating": 5, **fields})
