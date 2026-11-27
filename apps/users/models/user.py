"""User model: login by email, there is no username field."""

from typing import Any

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

from apps.common.models import BaseModel


class UserManager(BaseUserManager):
    """User manager: creates users by email and stores the email in lower case."""

    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email: str | None) -> str:
        """Strip the spaces at the edges and lower the case of the whole email, not only the domain."""
        return (email or "").strip().lower()

    def get_by_natural_key(self, username: str | None) -> "User":
        """Find the user at login: the entered email is first brought to the same form."""
        return super().get_by_natural_key(self.normalize_email(username))

    def _create_user(self, email: str, password: str | None, **extra_fields: Any) -> "User":
        """Create a user and hash the password: shared code for a regular user and a superuser."""
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields: Any) -> "User":
        """Create a regular user: no admin access and no superuser rights."""
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None = None, **extra_fields: Any) -> "User":
        """Create a superuser; this is how the createsuperuser command creates one."""
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields["is_staff"] is not True or extra_fields["is_superuser"] is not True:
            raise ValueError("Superuser must have is_staff=True and is_superuser=True")
        return self._create_user(email, password, **extra_fields)


class User(BaseModel, AbstractUser):
    """User: the login is the email, first and last name required, the role comes from the groups."""

    # AbstractUser is an abstract model, so an inherited field can be removed by setting it to None
    # (Django docs, "Field name hiding is not permitted"). Without username the login is the email
    # (USERNAME_FIELD), and Django's own manager, which needs a username, is replaced by UserManager.
    username = None
    date_joined = None

    email = models.EmailField(_("email address"), unique=True)
    first_name = models.CharField(_("first name"), max_length=150)
    last_name = models.CharField(_("last name"), max_length=150)
    landlord_verified_at = models.DateTimeField(_("landlord verified at"), null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    # createsuperuser asks for these fields after the email
    REQUIRED_FIELDS = ["first_name", "last_name"]

    class Meta:
        db_table = "users"
        verbose_name = _("User")
        verbose_name_plural = _("Users")
        ordering = ["email"]
        constraints = [
            models.UniqueConstraint(Lower("email"), name="unique_user_email_ci"),
        ]

    def __str__(self) -> str:
        return self.email
