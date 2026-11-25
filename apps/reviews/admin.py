from django.contrib import admin

from apps.reviews.models import Review


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("booking", "rating", "created_at")
    list_filter = ("rating",)
    search_fields = ("booking__listing__title", "booking__tenant__email", "comment")
    list_select_related = ("booking__listing",)
    autocomplete_fields = ("booking",)
    readonly_fields = ("created_at", "updated_at")
