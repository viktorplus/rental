"""Tests of the admin of places, addresses and listings."""

from django.contrib.auth import get_user_model
from django.forms.models import model_to_dict
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.activity.repositories import ListingVisitRepository
from apps.common.tests.admin_helpers import autocomplete_query_count, changelist_query_count
from apps.common.tests.factories import create_address, create_booking, create_listing, create_staff, create_user
from apps.listings.admin import ListingAdmin
from apps.listings.models import Address, District, Listing
from apps.users.constants import LANDLORD_GROUP, TENANT_GROUP
from apps.users.models import User


def create_admin() -> User:
    """Create the superuser admin@example.com."""
    return get_user_model().objects.create_superuser(email="admin@example.com", first_name="Admin", last_name="User")


class ListingOwnerAdminTests(TestCase):
    """The listing form applies the owner rule of the model: a new owner of a saved listing is a landlord."""

    def post_owner(self, listing: Listing, owner: User) -> HttpResponse:
        """Send the change form of the listing with its values and this owner."""
        data = {key: value for key, value in model_to_dict(listing).items() if value is not None}
        return self.client.post(reverse("admin:listings_listing_change", args=[listing.pk]),
                                {**data, "owner": owner.pk})

    def test_tenant_is_refused_and_landlord_is_saved(self) -> None:
        """A tenant as the new owner is a form error and changes nothing; another landlord is saved."""
        self.client.force_login(create_admin())
        listing = create_listing()
        owner = listing.owner
        response = self.post_owner(listing, create_user("tenant@example.com", TENANT_GROUP))
        self.assertContains(response, "Only a landlord can own a listing")
        self.assertEqual(Listing.objects.get(pk=listing.pk).owner, owner)
        landlord = create_user("landlord2@example.com", LANDLORD_GROUP)
        self.assertEqual(self.post_owner(listing, landlord).status_code, 302)
        self.assertEqual(Listing.objects.get(pk=listing.pk).owner, landlord)


class ListingDeleteAdminTests(TestCase):
    """The admin deletes a listing through ListingService, one by one and by the "delete selected" action."""

    def setUp(self) -> None:
        """Log in as the superuser."""
        self.client.force_login(create_admin())

    def test_delete_page_and_action_go_through_the_service(self) -> None:
        """Both ways delete softly and leave the log line of the service."""
        owner = create_user("landlord@example.com", LANDLORD_GROUP)
        one, two = create_listing(owner=owner), create_listing(owner=owner)
        with self.assertLogs("apps.listings.services.listings", "INFO") as logs:
            self.client.post(reverse("admin:listings_listing_delete", args=[one.pk]), {"post": "yes"})
            self.client.post(reverse("admin:listings_listing_changelist"),
                             {"action": "delete_selected", "_selected_action": [two.pk], "post": "yes"})
        self.assertEqual([Listing.all_objects.get(pk=listing.pk).is_deleted for listing in (one, two)], [True, True])
        self.assertEqual(len([line for line in logs.output if "deleted" in line]), 2)

    def test_listing_with_bookings_ahead_is_not_deleted(self) -> None:
        """A waiting request ahead keeps the listing: the delete page and the action give the API message."""
        owner = create_user("landlord@example.com", LANDLORD_GROUP)
        free, booked = create_listing(owner=owner), create_listing(owner=owner)
        create_booking(booked, create_user("tenant@example.com", TENANT_GROUP), start_in=10)
        page = self.client.post(reverse("admin:listings_listing_delete", args=[booked.pk]), {"post": "yes"},
                                follow=True)
        selected = {"action": "delete_selected", "_selected_action": [free.pk, booked.pk], "post": "yes"}
        action = self.client.post(reverse("admin:listings_listing_changelist"), selected, follow=True)
        for response in (page, action):
            self.assertContains(response, "The listing has upcoming bookings and cannot be deleted.")
        self.assertEqual([Listing.all_objects.get(pk=listing.pk).is_deleted for listing in (free, booked)],
                         [False, False])


class RestoreActionPermissionTests(TestCase):
    """The "restore" action is available only to a user with the permission to change listings."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a softly deleted listing."""
        cls.url = reverse("admin:listings_listing_changelist")
        cls.listing = create_listing()
        cls.listing.delete()

    def open_list_and_run_action(self, staff: User) -> HttpResponse:
        """Open the list as this staff member, try to run the action and return the list page."""
        self.client.force_login(staff)
        page = self.client.get(self.url)
        self.client.post(self.url, {"action": "restore", "_selected_action": [self.listing.pk]})
        return page

    def is_deleted(self) -> bool:
        """Tell whether the listing is deleted now, reading it from the database again."""
        return Listing.all_objects.get(pk=self.listing.pk).is_deleted

    def test_staff_with_view_permission_only_has_no_action(self) -> None:
        """A staff member with the view permission only neither sees nor runs the action."""
        page = self.open_list_and_run_action(create_staff("viewer@example.com", "listings.view_listing"))
        self.assertNotContains(page, 'value="restore"')
        self.assertTrue(self.is_deleted())

    def test_staff_with_change_permission_restores(self) -> None:
        """A staff member with the change permission sees the action and brings the listing back."""
        staff = create_staff("editor@example.com", "listings.view_listing", "listings.change_listing")
        page = self.open_list_and_run_action(staff)
        self.assertContains(page, 'value="restore"')
        self.assertFalse(self.is_deleted())


class RestoreConflictTests(TestCase):
    """A restore fails while the address is taken by another live listing."""

    def test_restore_reports_taken_address(self) -> None:
        """The admin gets a clear message, and the listing stays deleted."""
        address = create_address()
        old = create_listing(address=address)
        old.delete()
        create_listing(owner=create_user("other@example.com", LANDLORD_GROUP), address=address)
        self.client.force_login(create_admin())
        response = self.client.post(reverse("admin:listings_listing_changelist"),
                                    {"action": "restore", "_selected_action": [old.pk]}, follow=True)
        self.assertContains(response, "Not restored: a live listing at this address already exists")
        self.assertTrue(Listing.all_objects.get(pk=old.pk).is_deleted)


class LocationAutocompleteQueryTests(TestCase):
    """The address and district search hints do not make a query for every row."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a superuser and a city."""
        cls.admin = create_admin()
        cls.city = create_address().city

    def setUp(self) -> None:
        """Log in to the admin as the superuser."""
        self.client.force_login(self.admin)

    def test_address_query_count_does_not_grow_with_rows(self) -> None:
        """The number of address hint queries does not grow with the number of addresses."""
        few = autocomplete_query_count(self.client, "listings", "listing", "address")
        for _ in range(4):
            create_address()
        many = autocomplete_query_count(self.client, "listings", "listing", "address")
        self.assertEqual(few, many)

    def test_district_query_count_does_not_grow_with_rows(self) -> None:
        """The number of district hint queries does not grow with the number of districts."""
        District.objects.create(name="Mitte", city=self.city)
        few = autocomplete_query_count(self.client, "listings", "address", "district")
        for name in ("Pankow", "Wedding", "Moabit", "Neukoelln"):
            District.objects.create(name=name, city=self.city)
        many = autocomplete_query_count(self.client, "listings", "address", "district")
        self.assertEqual(few, many)


class ListingChangelistTests(TestCase):
    """Listing and address lists: query count, apartment in the list, search by house number and apartment."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a superuser, an owner and two addresses of one house with different apartments."""
        cls.admin = create_admin()
        cls.owner = create_user("owner@example.com", LANDLORD_GROUP)
        cls.district = District.objects.create(name="Mitte", city=create_address().city)
        cls.flat_a = create_address(street="Linienstrasse", house_number="17", apartment="3A")
        cls.flat_b = create_address(street="Linienstrasse", house_number="17", apartment="4B")
        cls.other = create_address(street="Torstrasse", house_number="99", apartment="5C")
        cls.listing_a = create_listing(owner=cls.owner, address=cls.flat_a, title="Flat A")
        cls.listing_b = create_listing(owner=cls.owner, address=cls.flat_b, title="Flat B")
        cls.listing_other = create_listing(owner=cls.owner, address=cls.other, title="Flat C")

    def setUp(self) -> None:
        """Log in to the admin as the superuser."""
        self.client.force_login(self.admin)

    def found(self, model_label: str, query: str = "") -> list[object]:
        """Return the objects the list page of this model shows with these search parameters."""
        response = self.client.get(reverse(f"admin:{model_label}_changelist") + query)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)

    def test_address_list_shows_apartment(self) -> None:
        """The address list has an apartment column."""
        response = self.client.get(reverse("admin:listings_address_changelist"))
        self.assertContains(response, "column-apartment")
        self.assertContains(response, "<td class=\"field-apartment\">3A</td>", html=False)

    def test_listing_list_shows_max_guests(self) -> None:
        """The listing list has a column with the guest limit next to the rooms."""
        response = self.client.get(reverse("admin:listings_listing_changelist"))
        self.assertContains(response, "column-max_guests")
        self.assertContains(response, f'<td class="field-max_guests">{self.listing_a.max_guests}</td>', html=False)

    def test_listing_list_shows_and_sorts_by_views(self) -> None:
        """The views column counts the people of the visit pairs and sorts; a listing nobody opened has 0."""
        guest, other = create_user("guest@example.com"), create_user("other@example.com")
        repository = ListingVisitRepository()
        for listing, user in ((self.listing_a, guest), (self.listing_b, guest), (self.listing_b, other),
                              (self.listing_a, guest), (self.listing_a, guest)):
            repository.touch(user, listing, timezone.now())
        column = ListingAdmin.list_display.index("views_count") + 1
        found = self.found("listings_listing", f"?o=-{column}")
        self.assertEqual([(listing, listing.views_count) for listing in found],
                         [(self.listing_b, 2), (self.listing_a, 1), (self.listing_other, 0)])
        response = self.client.get(reverse("admin:listings_listing_changelist"))
        self.assertContains(response, '<td class="field-views_count">2</td>', html=False)

    def test_address_search_by_apartment(self) -> None:
        """Searching addresses by apartment number finds only this apartment."""
        self.assertEqual(self.found("listings_address", "?q=4B"), [self.flat_b])

    def test_address_search_by_house_number(self) -> None:
        """Searching addresses by house number finds both apartments of this house."""
        self.assertEqual(set(self.found("listings_address", "?q=17")), {self.flat_a, self.flat_b})

    def test_listing_search_by_apartment(self) -> None:
        """Searching listings by apartment finds the listing at this address."""
        self.assertEqual(self.found("listings_listing", "?q=4B"), [self.listing_b])

    def test_listing_search_by_house_number(self) -> None:
        """Searching listings by house number finds both listings of this house."""
        self.assertEqual(set(self.found("listings_listing", "?q=17")), {self.listing_a, self.listing_b})

    def test_listing_list_query_count_does_not_grow_with_rows(self) -> None:
        """The number of listing list queries does not grow with the number of listings (list_select_related)."""
        few = changelist_query_count(self.client, "listings_listing")
        for _ in range(4):
            create_listing(owner=self.owner)
        many = changelist_query_count(self.client, "listings_listing")
        self.assertEqual(few, many)

    def test_address_list_query_count_does_not_grow_with_rows(self) -> None:
        """The number of address list queries does not grow with the number of addresses (list_select_related)."""
        Address.objects.filter(pk=self.flat_a.pk).update(district=self.district)
        few = changelist_query_count(self.client, "listings_address")
        for _ in range(4):
            Address.objects.filter(pk=create_address().pk).update(district=self.district)
        many = changelist_query_count(self.client, "listings_address")
        self.assertEqual(few, many)
