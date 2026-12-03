"""Admin of reviews."""

from django.contrib import admin
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from apps.common.admin import SoftDeleteAdmin
from apps.reviews.models import ListingRating, ListingRatingSummary, Review


@admin.register(Review)
class ReviewAdmin(SoftDeleteAdmin):  # guard: moderation, staff delete any review past the one-deletion rule
    """Reviews: deleted ones are visible and can be restored; the booking is picked by search."""

    list_display = ("booking", "rating", "created_at", "edited_at", "is_deleted")
    list_filter = ("rating", ("deleted_at", admin.EmptyFieldListFilter))
    search_fields = ("booking__listing__title", "booking__tenant__email", "comment")
    list_select_related = ("booking",)
    autocomplete_fields = ("booking",)
    # edited_at is set by the edit service: the admin only shows it.
    readonly_fields = ("edited_at", "created_at", "updated_at", "deleted_at")
    restore_conflict_message = _("Not restored: this booking already has a live review")

    def get_readonly_fields(self, request: HttpRequest, obj: Review | None = None) -> tuple[str, ...]:
        """A new review gets its rating and comment in the form; a saved one only shows them (GUARDED_FIELDS)."""
        return tuple(self.readonly_fields) if obj is None else (*self.readonly_fields, *Review.GUARDED_FIELDS)


class ListingRatingSummaryInline(admin.TabularInline):
    """The summaries of an AI rating; the admin of the rating is read-only, so they are only shown."""

    model = ListingRatingSummary


@admin.register(ListingRating)
class ListingRatingAdmin(admin.ModelAdmin):
    """AI ratings: the rate_listings command writes them, the admin only shows them."""

    list_display = ("address", "owner", "score", "reviews_count", "model_name", "computed_at")
    search_fields = ("address__street", "owner__email", "summaries__text")
    inlines = [ListingRatingSummaryInline]
    list_select_related = ("address", "owner")

    def has_add_permission(self, request: HttpRequest) -> bool:
        """Ratings come from the command, not from a form."""
        return False

    def has_change_permission(self, request: HttpRequest, obj: ListingRating | None = None) -> bool:
        """A rating is not edited by hand: the next run of the command computes it again."""
        return False
