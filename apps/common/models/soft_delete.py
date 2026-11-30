"""Soft delete: the record stays in the table and gets a deletion date."""

from datetime import datetime

from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class SoftDeleteQuerySet(models.QuerySet):
    """Queryset whose delete() sets the deletion date instead of erasing rows."""

    def delete(self) -> int:
        """Mark every record of the queryset as deleted and return their number."""
        return self._set_deleted_at(timezone.now())

    def hard_delete(self) -> tuple[int, dict[str, int]]:
        """Erase the records of the queryset from the table for real."""
        return super().delete()

    def restore(self) -> int:
        """Clear the deletion date of every record of the queryset and return their number."""
        return self._set_deleted_at(None)

    def _set_deleted_at(self, value: datetime | None) -> int:
        """Save the deletion date record by record, all or none: save() adds each change to the history."""
        with transaction.atomic(using=self.db):
            records = list(self)
            for record in records:
                record.deleted_at = value
                record.save(update_fields=["deleted_at"])
        return len(records)


class SoftDeleteManager(models.Manager.from_queryset(SoftDeleteQuerySet)):
    """Default manager: returns live records only."""

    def get_queryset(self) -> SoftDeleteQuerySet:
        """Return the records without a deletion date."""
        return super().get_queryset().filter(deleted_at__isnull=True)


class SoftDeleteModel(models.Model):
    """Adds the deleted_at field and two managers: objects for live records, all_objects for all of them."""

    deleted_at = models.DateTimeField(_("deleted at"), null=True, blank=True)

    objects = SoftDeleteManager()
    all_objects = SoftDeleteQuerySet.as_manager()

    class Meta:
        abstract = True

    def delete(self, using: str | None = None, keep_parents: bool = False) -> None:
        """Mark the record as deleted: set the date and save this field only."""
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at"])

    def hard_delete(self, using: str | None = None, keep_parents: bool = False) -> tuple[int, dict[str, int]]:
        """Erase the record from the table for real."""
        return super().delete(using=using, keep_parents=keep_parents)

    def restore(self) -> None:
        """Bring a deleted record back: clear the deletion date."""
        self.deleted_at = None
        self.save(update_fields=["deleted_at"])

    @property
    def is_deleted(self) -> bool:
        """Tell whether the record is deleted: True while the deletion date is set."""
        return self.deleted_at is not None
