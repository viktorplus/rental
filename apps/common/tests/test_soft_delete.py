"""Soft delete and restore change the update date of a record, both one by one and by a queryset."""

from datetime import timedelta

from django.db import connection, models
from django.test import TestCase
from django.test.utils import isolate_apps
from django.utils import timezone

from apps.common.models import SoftDeleteModel, TimeStampedModel


class SoftDeleteUpdatedAtTests(TestCase):
    """A deletion or a restore is a change: updated_at moves, if the model has it."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create two test models outside the test transaction: one with updated_at, one without."""
        with isolate_apps("apps.common"):

            class Note(TimeStampedModel, SoftDeleteModel):
                """A soft-deleted record with creation and update dates."""

            class Mark(SoftDeleteModel):
                """A soft-deleted record without dates."""

        cls.note_model, cls.mark_model = Note, Mark
        with connection.schema_editor() as editor:
            editor.create_model(Note)
            editor.create_model(Mark)
        super().setUpClass()

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop the test tables after the test transaction is rolled back."""
        super().tearDownClass()
        with connection.schema_editor() as editor:
            editor.delete_model(cls.note_model)
            editor.delete_model(cls.mark_model)

    def old_note(self) -> models.Model:
        """Return a note whose update date lies a day back (update() leaves auto_now alone)."""
        note = self.note_model.objects.create()
        self.past = timezone.now() - timedelta(days=1)
        self.note_model.all_objects.filter(pk=note.pk).update(updated_at=self.past)
        return note

    def updated_at(self, note: models.Model) -> object:
        """Read the update date of the note from the table."""
        return self.note_model.all_objects.get(pk=note.pk).updated_at

    def test_record_delete_and_restore_move_updated_at(self) -> None:
        """delete() and restore() of one record write a new updated_at."""
        note = self.old_note()
        note = self.note_model.all_objects.get(pk=note.pk)
        note.delete()
        self.assertGreater(self.updated_at(note), self.past)

        self.note_model.all_objects.filter(pk=note.pk).update(updated_at=self.past)
        note = self.note_model.all_objects.get(pk=note.pk)
        note.restore()
        self.assertGreater(self.updated_at(note), self.past)

    def test_queryset_delete_and_restore_move_updated_at(self) -> None:
        """delete() and restore() of a queryset write a new updated_at to every record."""
        note = self.old_note()
        self.note_model.objects.filter(pk=note.pk).delete()
        self.assertIsNotNone(self.note_model.all_objects.get(pk=note.pk).deleted_at)
        self.assertGreater(self.updated_at(note), self.past)

        self.note_model.all_objects.filter(pk=note.pk).update(updated_at=self.past)
        self.note_model.all_objects.filter(pk=note.pk).restore()
        self.assertIsNone(self.note_model.all_objects.get(pk=note.pk).deleted_at)
        self.assertGreater(self.updated_at(note), self.past)

    def test_model_without_updated_at_is_still_soft_deleted(self) -> None:
        """A model without updated_at is deleted and restored by the deletion date alone."""
        mark = self.mark_model.objects.create()
        mark.delete()
        self.assertFalse(self.mark_model.objects.filter(pk=mark.pk).exists())
        mark.restore()
        self.mark_model.objects.filter(pk=mark.pk).delete()
        self.assertFalse(self.mark_model.objects.filter(pk=mark.pk).exists())
        self.mark_model.all_objects.filter(pk=mark.pk).restore()
        self.assertTrue(self.mark_model.objects.filter(pk=mark.pk).exists())
