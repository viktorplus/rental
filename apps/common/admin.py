"""Admin base for softly deleted models: deleted records stay visible and can be restored."""

from django.contrib import admin, messages
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from apps.common.models import SoftDeleteModel


class SoftDeleteAdmin(admin.ModelAdmin):
    """Admin of a SoftDeleteModel: lists deleted records too, shows a "deleted" column, offers "restore"."""

    # Text for a restore that breaks a "one live record" rule; every subclass names its own rule.
    restore_conflict_message: str
    actions = ["restore"]

    def get_queryset(self, request: HttpRequest) -> QuerySet:
        """Return all records, softly deleted ones included: the objects manager hides them."""
        return self.model.all_objects.all()

    @admin.display(boolean=True, description=_("deleted"))
    def is_deleted(self, obj: SoftDeleteModel) -> bool:
        """The "deleted" column: a tick for softly deleted records."""
        return obj.is_deleted

    def get_deleted_objects(self, objs: QuerySet, request: HttpRequest
                            ) -> tuple[list[str], dict[str, int], set[str], list[str]]:
        """Confirm the deletion without walking the related objects: the deletion is soft, nothing cascades."""
        return [str(obj) for obj in objs], {self.model._meta.verbose_name_plural: len(objs)}, set(), []

    @admin.action(description=_("Restore selected (undo deletion)"), permissions=["change"])
    def restore(self, request: HttpRequest, queryset: QuerySet) -> None:
        """Bring the deleted records back; if a live record already takes their place, restore nothing."""
        try:
            with transaction.atomic():
                count = queryset.restore()
        except IntegrityError:
            self.message_user(request, self.restore_conflict_message, messages.ERROR)
            return
        self.message_user(request, _("Restored: %(count)s") % {"count": count}, messages.SUCCESS)
