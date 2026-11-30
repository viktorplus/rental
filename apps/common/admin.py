"""Admin bases: the change history of a record, and softly deleted records that stay visible and can be restored."""

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils.translation import gettext_lazy as _
from simple_history.admin import SimpleHistoryAdmin

from apps.common.models import SoftDeleteModel


class ChangeHistoryAdmin(SimpleHistoryAdmin):
    """Admin with the "History" page: who changed the record, when and what; reverting needs the change right."""

    def history_form_view(self, request: HttpRequest, object_id: str, version_id: str,
                          extra_context: dict | None = None) -> HttpResponse:
        """Show a past version of the record; saving it is refused by the rule that hides the "Revert" button."""
        # The library saves a posted past version for anyone who may view the history, past the rules of the form.
        if request.method == "POST" and self.revert_disabled(request, self.get_object(request, object_id)):
            raise PermissionDenied
        return super().history_form_view(request, object_id, version_id, extra_context)


class SoftDeleteAdmin(ChangeHistoryAdmin):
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
