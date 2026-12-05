"""User serializers: registration, the links of the mails, profile and profile edit."""

from typing import Any

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.users.constants import LANDLORD_PERMISSION, PASSWORD_RESET, ROLE_GROUPS, TENANT_PERMISSION
from apps.users.models import User
from apps.users.tokens import read_token


class PasswordPairSerializer(serializers.Serializer):
    """A password twice: both must match and pass Django's validators. A subclass names whose password it is."""

    # Spaces in a password matter, hence trim_whitespace=False.
    password = serializers.CharField(write_only=True, trim_whitespace=False, style={"input_type": "password"})
    password2 = serializers.CharField(write_only=True, trim_whitespace=False, style={"input_type": "password"})

    def password_owner(self, attrs: dict[str, Any]) -> User:
        """Return the user whose password it is: "too similar to the name or email" is checked against them."""
        raise NotImplementedError

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Check that both passwords match, then check the password with Django's validators."""
        # password2 only confirms password: the service does not need it, so it leaves validated_data here.
        if attrs.pop("password2") != attrs["password"]:
            raise serializers.ValidationError({"password2": _("Passwords do not match")})
        try:
            validate_password(attrs["password"], self.password_owner(attrs))
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return attrs


class RegisterSerializer(PasswordPairSerializer):
    """Input of a registration: name, last name, email, the password twice and the wish to let housing."""

    # The limits are those of the model fields: the form accepts exactly what the table can store.
    first_name = serializers.CharField(max_length=User._meta.get_field("first_name").max_length)
    last_name = serializers.CharField(max_length=User._meta.get_field("last_name").max_length)
    email = serializers.EmailField(max_length=User._meta.get_field("email").max_length)
    is_landlord = serializers.BooleanField(default=False)

    def validate_email(self, email: str) -> str:
        """Bring the email to the form it is stored in: lower case, no spaces at the edges."""
        return User.objects.normalize_email(email)

    def password_owner(self, attrs: dict[str, Any]) -> User:
        """The future user, not saved."""
        return User(email=attrs["email"], first_name=attrs["first_name"], last_name=attrs["last_name"])


class TokenSerializer(serializers.Serializer):
    """The token of the link in the mail: the start of the inputs of the mail links."""

    token = serializers.CharField(help_text=_("The part of the mail link after token=."))


class ConfirmEmailSerializer(TokenSerializer):
    """Input of auth/confirm-email/: the token of the link and the password given at the registration."""

    password = serializers.CharField(write_only=True, trim_whitespace=False, style={"input_type": "password"},
                                     help_text=_("The password given at the registration."))


class PasswordResetRequestSerializer(serializers.Serializer):
    """Input of auth/password-reset/: the email that the link to a new password goes to."""

    email = serializers.EmailField(max_length=User._meta.get_field("email").max_length)

    def validate_email(self, email: str) -> str:
        """Bring the email to the form it is stored in, as at registration."""
        return User.objects.normalize_email(email)


class PasswordResetSerializer(TokenSerializer, PasswordPairSerializer):
    """Input of auth/password-reset/confirm/: the token of the link and the new password twice."""

    def password_owner(self, attrs: dict[str, Any]) -> User:
        """The user of the token; a bad token is 400 invalid_token before any check of the password."""
        return read_token(attrs["token"], PASSWORD_RESET)


class UserSerializer(serializers.ModelSerializer):
    """A profile in an API response, roles as names. A separate class edits the profile: ProfileUpdateSerializer."""

    groups = serializers.SerializerMethodField()
    is_landlord = serializers.SerializerMethodField(help_text=_(
        "Whether the user may add listings: as a landlord, by a permission of their own or as a superuser."))
    # The site offers auth/become-landlord/ only to those it lets in; a moderator without a role is not one of them.
    is_tenant = serializers.SerializerMethodField(help_text=_(
        "Whether the user may book and become a landlord: as a tenant, by a permission of their own or as a "
        "superuser."))
    # A landlord learns that their listings are not in the catalog yet; the date of the check is for the admin.
    landlord_verified = serializers.SerializerMethodField(help_text=_(
        "Whether an administrator has verified the landlord: until then the listings are not in the catalog."))

    class Meta:
        model = User
        fields = ("id", "email", "first_name", "last_name", "groups", "is_landlord", "is_tenant", "landlord_verified")
        read_only_fields = fields

    def get_groups(self, user: User) -> list[str]:
        """The roles of the user in the order of ROLE_GROUPS; other groups, staff ones included, are not shown."""
        names = {group.name for group in user.groups.all()}
        return [name for name in ROLE_GROUPS if name in names]

    def get_is_landlord(self, user: User) -> bool:
        """Tell whether the user is a landlord, as IsLandlord does."""
        return user.has_perm(LANDLORD_PERMISSION)

    def get_is_tenant(self, user: User) -> bool:
        """Tell whether the user is a tenant, as IsTenant does."""
        return user.has_perm(TENANT_PERMISSION)

    def get_landlord_verified(self, user: User) -> bool:
        """Tell whether an administrator has verified the landlord."""
        return user.landlord_verified_at is not None


class ProfileUpdateSerializer(serializers.ModelSerializer):
    """Input of a profile edit: only the first and last name; the email, role and any other keys are not read."""

    class Meta:
        model = User
        fields = ("first_name", "last_name")
