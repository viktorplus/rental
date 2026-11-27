"""Admin of reviews."""

from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from apps.common.admin import SoftDeleteAdmin
from apps.reviews.models import Review


@admin.register(Review)
class ReviewAdmin(SoftDeleteAdmin):
    """Reviews: deleted ones are visible and can be restored; the booking is picked by search."""

    list_display = ("booking", "rating", "created_at", "edited_at", "is_deleted")
    list_filter = ("rating", ("deleted_at", admin.EmptyFieldListFilter))
    search_fields = ("booking__listing__title", "booking__tenant__email", "comment")
    list_select_related = ("booking",)
    autocomplete_fields = ("booking",)
    # edited_at is set by the edit service: the admin only shows it.
    readonly_fields = ("edited_at", "created_at", "updated_at", "deleted_at")
    restore_conflict_message = _("Not restored: this booking already has a live review")
