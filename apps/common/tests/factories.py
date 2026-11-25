from datetime import timedelta
from itertools import count

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.utils import timezone

from apps.bookings.choices import BookingStatus
from apps.bookings.models import Booking
from apps.listings.models import Address, City, Land, Listing

User = get_user_model()
_house_numbers = count(1)


def create_user(email, *groups, **fields):
    user = User.objects.create_user(email=email, first_name="Test", **fields)
    for name in groups:
        user.groups.add(Group.objects.get(name=name))
    return user


def create_staff(email, *permissions):
    staff = User.objects.create_user(email=email, first_name="Staff", is_staff=True)
    for permission in permissions:
        app_label, codename = permission.split(".")
        staff.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
    return staff


def create_address(street="Torstraße", house_number=None):
    land, _ = Land.objects.get_or_create(name="Berlin")
    city, _ = City.objects.get_or_create(land=land, name="Berlin")
    return Address.objects.create(street=street, house_number=house_number or str(next(_house_numbers)),
                                  postal_code="10119", city=city)


def create_listing(owner=None, address=None, **fields):
    data = {"title": "Altbau in Mitte", "description": "Hell", "price": 80, "rooms": 2, "housing_type": "apartment"}
    return Listing.objects.create(owner=owner or create_user("owner@example.com"),
                                  address=address or create_address(), **{**data, **fields})


def booking_data(listing, tenant, start_in=10, nights=3, **fields):
    start = timezone.localdate() + timedelta(days=start_in)
    if fields.get("status") == BookingStatus.CANCELLED:
        fields.setdefault("cancelled_at", timezone.now())
    return {"listing": listing, "tenant": tenant, "start_date": start, "end_date": start + timedelta(days=nights),
            "total_price": listing.price * max(nights, 1), **fields}


def create_booking(listing, tenant, start_in=10, nights=3, **fields):
    return Booking.objects.create(**booking_data(listing, tenant, start_in, nights, **fields))
