from django.db import models


class BookingStatus(models.TextChoices):
    # pending -> confirmed | rejected (решает арендодатель); pending/confirmed -> cancelled (арендатор);
    # confirmed -> completed (после даты выезда); pending -> expired (дата заезда наступила, а арендодатель
    # так и не ответил: подтвердить задним числом нельзя).
    PENDING = "pending", "Ожидает подтверждения"
    CONFIRMED = "confirmed", "Подтверждена"
    REJECTED = "rejected", "Отклонена"
    CANCELLED = "cancelled", "Отменена"
    COMPLETED = "completed", "Завершена"
    EXPIRED = "expired", "Истекла"