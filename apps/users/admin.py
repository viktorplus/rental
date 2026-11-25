from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.db.models import Exists, OuterRef
from django.utils import timezone
from apps.listings.models import Listing
from apps.users.constants import LANDLORD_GROUP

# Вне models пользователя модель берут через get_user_model(): она читает AUTH_USER_MODEL,
# и код не привязан к конкретному классу.
User = get_user_model()

# admin.site.register(User) не годится: пароль стал бы обычным текстовым полем и сохранился
# бы без хеширования. UserAdmin даёт форму пароля с хешированием; поля перечисляем свои,
# потому что у стандартного UserAdmin в списках username и date_joined, а у нас их нет.


class AwaitingVerificationFilter(admin.SimpleListFilter):
    """«Ждут проверки»: арендодатель, у которого уже есть объявление, а отметки проверки нет.
    Пока её нет, объявления не видны на сайте: админ находит таких здесь и проверяет."""
    title = "проверка владельца"
    parameter_name = "verification"
    def lookups(self, request, model_admin):
        return [("pending", "ждут проверки")]
    def queryset(self, request, queryset):
        if self.value() != "pending":
            return queryset
        # Exists, а не join через listings: у владельца с тремя объявлениями строка не задвоится
        has_listing = Exists(Listing.objects.filter(owner=OuterRef("pk")))
        return queryset.filter(groups__name=LANDLORD_GROUP, landlord_verified_at__isnull=True).filter(has_listing)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff", "is_active")
    list_filter = (AwaitingVerificationFilter, "is_staff", "is_superuser", "is_active", "groups")
    search_fields = ("email", "first_name", "last_name")
    readonly_fields = ("last_login", "created_at", "updated_at")
    actions = ("verify_landlords",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Личные данные", {"fields": ("first_name", "last_name")}),
        ("Права", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Проверка владельца", {"fields": ("landlord_verified_at",)}),
        ("Даты", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    # форма «Добавить пользователя»
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "first_name", "password1", "password2")}),
    )

        # permissions=["change"]: действие меняет данные, поэтому доступно только с правом change
    # (has_change_permission). Без этого его видел бы и запускал сотрудник с одним правом view.
    @admin.action(description="Верифицировать владельца", permissions=["change"])
    def verify_landlords(self, request, queryset):
        # Уже проверенным отметку не обновляем: в ней дата первой проверки.
        # Отметку ставит только админ — API для этого нет в приложении, делается только через админку.
        count = queryset.filter(landlord_verified_at__isnull=True).update(landlord_verified_at=timezone.now())
        self.message_user(request, f"Верифицировано владельцев: {count}", messages.SUCCESS)