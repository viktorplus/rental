from django.db import models


class BookingStatus(models.TextChoices):
    PENDING = "pending", "Ожидает подтверждения"
    CONFIRMED = "confirmed", "Подтверждена"
    REJECTED = "rejected", "Отклонена"
    CANCELLED = "cancelled", "Отменена"
    COMPLETED = "completed", "Завершена"
    EXPIRED = "expired", "Истекла"
