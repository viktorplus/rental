from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower

from apps.common.models import BaseModel


class UserManager(BaseUserManager):
    """Менеджер для входа по email: стандартный UserManager требует username."""

    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        # Стандартный normalize_email приводит к нижнему регистру только часть после @
        # (Anna@Example.COM -> Anna@example.com), и тогда Anna@x.de и anna@x.de — два аккаунта.
        # У нас email — логин, поэтому весь адрес в нижнем регистре: Anna@Example.COM -> anna@example.com.
        return (email or "").strip().lower()

    def get_by_natural_key(self, username):
        # вход (ModelBackend, админка, createsuperuser) ищет пользователя по email в том же виде, в каком он хранится
        return super().get_by_natural_key(self.normalize_email(username))

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        # set_password хранит хеш, а не сам пароль
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields["is_staff"] is not True or extra_fields["is_superuser"] is not True:
            raise ValueError("Superuser must have is_staff=True and is_superuser=True")
        return self._create_user(email, password, **extra_fields)


class User(BaseModel, AbstractUser):
    # Поля AbstractUser можно убрать, присвоив None:
    # username — вход по email; date_joined — то же самое, что created_at из BaseModel
    username = None
    date_joined = None

    email = models.EmailField("email", unique=True)
    # «Имя» из задания — обязательное (у AbstractUser first_name может быть пустым)
    first_name = models.CharField("имя", max_length=150)
    # Когда админ проверил арендодателя; пусто — не проверен, и его объявления на сайте не показываются.
    # В жизни проверка — документы владельца; в проекте достаточно отметки, её ставит админ.
    landlord_verified_at = models.DateTimeField("владелец проверен", null=True, blank=True)

    # Поля роли нет: роль — членство в группе tenant или landlord (apps.users.constants)

    objects = UserManager()

    # поле для входа; createsuperuser спрашивает его первым
    USERNAME_FIELD = "email"
    # что ещё спросит createsuperuser (кроме USERNAME_FIELD и пароля)
    REQUIRED_FIELDS = ["first_name"]

    class Meta:
        db_table = "users"
        verbose_name = "пользователь"
        verbose_name_plural = "пользователи"
        ordering = ["email"]
        constraints = [
            # Нижний регистр ставит менеджер, но objects.create(), save() и update() его обходят,
            # а SQLite сравнивает строки побайтно: A@x.io и a@x.io были бы двумя аккаунтами.
            # Ограничение на LOWER(email) держит правило в самой базе — на SQLite и на MySQL.
            models.UniqueConstraint(Lower("email"), name="unique_user_email_ci"),
        ]

    def __str__(self):
        return self.email