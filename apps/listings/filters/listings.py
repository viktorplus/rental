"""Catalog filters: the query parameters of listings/ that narrow the public listings down."""

from typing import Any

from django import forms
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django_filters import CharFilter, ChoiceFilter, DateFilter, FilterSet, ModelChoiceFilter, NumberFilter
from rest_framework.filters import SearchFilter
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.bookings.models import new_booking_date_errors
from apps.bookings.repositories.bookings import occupying
from apps.listings.choices import HousingType
from apps.listings.constants import MAX_GUESTS, MIN_GUESTS
from apps.listings.models import City, Listing, ListingTranslation, up_to_date

# Pairs of range parameters: the lower bound may not be above the upper one.
RANGES = (("price_min", "price_max"), ("rooms_min", "rooms_max"))
# The parameter of each booking date: an error of a booking date goes under its name.
DATE_PARAMETERS = {"start_date": "available_from", "end_date": "available_to"}
# Without it a date would be read by the language of the request: 02/01/2027 in English, 02.01.2027 in German.
DATE_FORMATS = ["%Y-%m-%d"]


class ListingFilterForm(forms.Form):
    """The form django-filter checks the parameters with: on top of each value, the ranges as a whole."""

    def clean(self) -> dict[str, Any]:
        """Turn a range whose lower bound is above the upper one into an error of the lower parameter."""
        cleaned = super().clean()
        for low, high in RANGES:
            if cleaned.get(low) is not None and cleaned.get(high) is not None and cleaned[low] > cleaned[high]:
                self.add_error(low, _("Must not be greater than the upper bound."))
        self.clean_free_dates(cleaned)
        return cleaned

    def clean_free_dates(self, cleaned: dict[str, Any]) -> None:
        """The free dates come as a pair: both or none, and only dates a booking would take."""
        if self.errors.get("available_from") or self.errors.get("available_to"):
            return
        start, end = cleaned.get("available_from"), cleaned.get("available_to")
        # The error goes under the missing date; its text names no parameter: the site shows it by the field label.
        if bool(start) != bool(end):
            self.add_error("available_from" if end else "available_to", _("Set both dates: check-in and check-out."))
        elif start and end:
            # The date rules of a new booking itself: dates it would refuse find nothing to book.
            for field, error in new_booking_date_errors(start, end, timezone.localdate()).items():
                self.add_error(DATE_PARAMETERS[field], error)


class ListingSearchFilter(SearchFilter):
    """?search=: every word is in the title or the description, of the original or of a translation that is shown."""

    def filter_queryset(self, request: Request, queryset: QuerySet[Listing], view: APIView) -> QuerySet[Listing]:
        """Leave the listings that have every word of the search."""
        shown = ListingTranslation.objects.filter(up_to_date(), listing=OuterRef("pk"))
        for word in self.get_search_terms(request):
            # The fields of a listing and of its translation have the same names.
            text = Q(title__icontains=word) | Q(description__icontains=word)
            queryset = queryset.filter(text | Exists(shown.filter(text)))
        return queryset


class WholeNumberFilter(NumberFilter):
    """A number of rooms or guests: 2.5 is a wrong value, where NumberFilter would drop the fraction."""

    field_class = forms.IntegerField


class ListingFilter(FilterSet):
    """Price and rooms from-to, guests, the housing type and the place; an empty parameter is not applied.

    A wrong value is a form error: DjangoFilterBackend raises it as a ValidationError, the common handler answers
    400 invalid with the parameter under fields.
    """

    # label is the description of the parameter in Swagger.
    price_min = NumberFilter(field_name="price", lookup_expr="gte", label=_("Night price from"))
    price_max = NumberFilter(field_name="price", lookup_expr="lte", label=_("Night price up to"))
    rooms_min = WholeNumberFilter(field_name="rooms", lookup_expr="gte", label=_("Number of rooms from"))
    rooms_max = WholeNumberFilter(field_name="rooms", lookup_expr="lte", label=_("Number of rooms up to"))
    # The bounds of Listing.max_guests: no listing takes a number of guests outside them.
    guests = WholeNumberFilter(field_name="max_guests", lookup_expr="gte", min_value=MIN_GUESTS, max_value=MAX_GUESTS,
                               label=_("Number of guests the listing must take"))
    housing_type = ChoiceFilter(choices=HousingType.choices, label=_("Kind of housing"))
    city = ModelChoiceFilter(field_name="address__city", queryset=City.objects.all(),
                             label=_("City, its id from locations/cities/"))
    location = CharFilter(method="filter_location", label=_("Part of the city, district or land name"))
    # Both dates make one filter: it runs once, under the name of the first one.
    available_from = DateFilter(method="filter_free_dates", input_formats=DATE_FORMATS,
                                label=_("Free from this check-in date (with available_to)"))
    available_to = DateFilter(method="filter_free_dates", input_formats=DATE_FORMATS,
                              label=_("Free until this check-out date (with available_from)"))

    class Meta:
        model = Listing
        fields = ["price_min", "price_max", "rooms_min", "rooms_max", "guests", "housing_type", "city",
                  "location", "available_from", "available_to"]
        form = ListingFilterForm

    def filter_location(self, queryset: QuerySet[Listing], name: str, value: str) -> QuerySet[Listing]:
        """Leave the listings whose city, district or land name contains the text, ignoring letter case."""
        # One condition with OR over three tables: the address, city, district and land are already joined
        # for the answer (select_related), and a foreign key never multiplies the rows.
        return queryset.filter(Q(address__city__name__icontains=value) | Q(address__district__name__icontains=value)
                               | Q(address__city__land__name__icontains=value))

    def filter_free_dates(self, queryset: QuerySet[Listing], name: str, value: Any) -> QuerySet[Listing]:
        """Leave the listings that no booking holds on a night from available_from to available_to."""
        if name != "available_from":
            return queryset
        start, end = value, self.form.cleaned_data["available_to"]
        # The overlap rule of a new booking, the same as in BookingRepository.has_overlap.
        taken = occupying(start, end, timezone.localdate()).filter(listing=OuterRef("pk"))
        return queryset.exclude(Exists(taken))
