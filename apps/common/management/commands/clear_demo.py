"""The clear_demo command: deletes the demo people of seed and everything that depends on them."""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction
from django.db.models import Model, Q, QuerySet

from apps.activity.models import ListingVisit, ListingVisitArchive, SearchRecord
from apps.bookings.models import Booking
from apps.common.demo.people import demo_users
from apps.listings.models import Address, Listing, ListingPhoto, ListingTranslation
from apps.listings.repositories import ListingPhotoRepository
from apps.reviews.models import ListingRating, Review
from apps.users.models import User


def history_of(objects: dict[type[Model], QuerySet]) -> list[QuerySet]:
    """Return the history rows (django-simple-history) of these objects, by keys read now.

    The keys are read before the deletion: deleting an object writes one more history row, and that one goes too.
    """
    return [model.history.filter(id__in=list(queryset.values_list("pk", flat=True)))
            for model, queryset in objects.items()]


class Command(BaseCommand):
    """Show what belongs to the demo people (demo_users()) and, with --yes, delete it; nobody else is touched."""

    help = "Show the demo data of seed; with --yes delete the demo users and everything that depends on them"

    def add_arguments(self, parser: CommandParser) -> None:
        """The only flag --yes: delete; without it the command only counts."""
        parser.add_argument("--yes", action="store_true", help="Delete the demo data shown")

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        """Count the demo data; with --yes delete it in an order no PROTECT relation stops, in one transaction."""
        users = demo_users()
        listings = Listing.all_objects.filter(owner__in=users)
        bookings = Booking.objects.filter(Q(tenant__in=users) | Q(listing__in=listings))
        reviews = Review.all_objects.filter(booking__in=bookings)
        ratings = ListingRating.objects.filter(owner__in=users)
        visits = ListingVisit.objects.filter(Q(user__in=users) | Q(listing__in=listings))
        archived = ListingVisitArchive.objects.filter(Q(user__in=users) | Q(listing__in=listings))
        searches = SearchRecord.objects.filter(user__in=users)
        photos = ListingPhoto.objects.filter(listing__in=listings)
        # An address of the demo data stays while a listing or an AI rating of somebody else still points to it.
        addresses = (Address.objects.filter(Q(listings__in=listings) | Q(ai_ratings__in=ratings))
                     .exclude(listings__in=Listing.all_objects.exclude(owner__in=users))
                     .exclude(ai_ratings__in=ListingRating.objects.exclude(owner__in=users)).distinct())
        if not users.exists():
            self.stdout.write("No demo data.")
            return
        history = history_of({User: users, Listing: listings, Booking: bookings, Review: reviews, Address: addresses})
        # Other people's bookings and reviews go together with the demo listing they belong to, and demo tenants'
        # bookings of other people's listings go with the tenant: they are named apart.
        counts = {
            "demo users": users,
            "listings": listings,
            "listing photos": photos,
            "listing translations": ListingTranslation.objects.filter(listing__in=listings),
            "AI ratings": ratings,
            "bookings": bookings,
            "  of them other people's bookings of demo listings": bookings.exclude(tenant__in=users),
            "  of them demo tenants' bookings of other people's listings": bookings.exclude(listing__in=listings),
            "reviews": reviews,
            "  of them other people's reviews of demo listings": reviews.exclude(booking__tenant__in=users),
            "listing visits": visits,
            "archived listing visits": archived,
            "search records": searches,
            "addresses nobody else uses": addresses,
        }
        for label, queryset in counts.items():
            self.stdout.write(f"{label}: {queryset.count()}")
        self.stdout.write(f"history records: {sum(queryset.count() for queryset in history)}")
        if not options["yes"]:
            self.stdout.write("Nothing deleted. Run with --yes to delete.")
            return
        # The keys of the addresses are read before their listings go: afterwards the query above finds none.
        addresses = Address.objects.filter(pk__in=list(addresses.values_list("pk", flat=True)))
        # Review and Listing keep deleted rows (soft delete): hard_delete() erases those too.
        reviews.hard_delete()
        for queryset in (bookings, ratings, visits, archived, searches):
            queryset.delete()
        # Photos one by one, as the API deletes them: the files leave the media folder after the commit.
        repository = ListingPhotoRepository()
        for photo in photos:
            repository.delete(photo)
        listings.hard_delete()
        addresses.delete()
        users.delete()
        for queryset in history:
            queryset.delete()
        self.stdout.write(self.style.SUCCESS("Demo data deleted"))
