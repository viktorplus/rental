from django.db import models
from django.utils import timezone

# Мягкое удаление: запись не стирается из таблицы, а помечается временем удаления (deleted_at).
# Брони и отзывы ссылаются на объявление — настоящий DELETE потерял бы историю.


class SoftDeleteQuerySet(models.QuerySet):
    """delete() у набора записей — тоже мягкое; настоящее удаление — hard_delete()."""

    def delete(self):
        # один UPDATE на все записи; сигналы delete и каскады не срабатывают
        return self.update(deleted_at=timezone.now())

    def hard_delete(self):
        return super().delete()

    def restore(self):
        return self.update(deleted_at=None)


class SoftDeleteManager(models.Manager.from_queryset(SoftDeleteQuerySet)):
    """Менеджер по умолчанию: только неудалённые записи."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class SoftDeleteModel(models.Model):
    deleted_at = models.DateTimeField("удалено", null=True, blank=True)

    # Первый объявленный менеджер — менеджер по умолчанию (_default_manager): его берут
    # связи (user.listings), админка и формы, поэтому он показывает только «живые» записи.
    objects = SoftDeleteManager()
    # все записи, включая удалённые: для админки, восстановления и истории
    all_objects = SoftDeleteQuerySet.as_manager()

    class Meta:
        abstract = True

    # Сигнатура как у Model.delete: админка вызывает delete(using=..., keep_parents=...)
    def delete(self, using=None, keep_parents=False):
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at"])

    def hard_delete(self, using=None, keep_parents=False):
        return super().delete(using=using, keep_parents=keep_parents)

    def restore(self):
        self.deleted_at = None
        self.save(update_fields=["deleted_at"])