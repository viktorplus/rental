"""Filter backends shared by the apps."""

from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter
from rest_framework.request import Request
from rest_framework.views import APIView


class StrictOrderingFilter(OrderingFilter):
    """?ordering= like in DRF, but an unknown field is 400 invalid with fields.ordering instead of being skipped.

    DRF drops an unknown field silently and answers 200 in the default order: the client would not learn that its
    parameter had no effect. Every ordering, the default one too, ends with pk.
    """

    # The text of the parameter in Swagger (DRF writes a general one).
    ordering_description = _("Field to sort by: price, created_at, reviews_count or views_count; a minus sign "
                             "sorts downwards, for example -price. An unknown field is 400.")

    def get_ordering(self, request: Request, queryset: QuerySet, view: APIView) -> list[str] | None:
        """Return the requested or the default ordering with pk as the last key."""
        # Prices, dates and counters repeat; with equal values the database may return the rows in any order,
        # and a row would show up on two pages while another one on none. pk is unique, so the order is stable.
        ordering = super().get_ordering(request, queryset, view)
        if ordering and not any(field.lstrip("-") == "pk" for field in ordering):
            ordering = [*ordering, "pk"]
        return ordering

    def remove_invalid_fields(self, queryset: QuerySet, fields: list[str], view: APIView,
                              request: Request) -> list[str]:
        """Return the valid fields; if any field is not among ordering_fields, raise a ValidationError."""
        valid = super().remove_invalid_fields(queryset, fields, view, request)
        unknown = [field for field in fields if field not in valid]
        if unknown:
            raise ValidationError({self.ordering_param: [
                _("Unknown ordering field: %(field)s.") % {"field": field} for field in unknown]})
        return valid
